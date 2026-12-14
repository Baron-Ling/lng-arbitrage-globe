"""Regenerate tests/fixtures/model_inputs.json: a small network with fixed
prices and a set of scenario cases. Run from the repo root:

    python tests/fixtures/make_model_inputs.py
"""

import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from lngglobe import config, model, routes, terminals  # noqa: E402

IDS = ["sabine_pass", "ras_laffan", "qalhat", "gorgon", "bonny",
       "gate", "sodegaura", "dapeng", "dahej"]


def main():
    rows = [r for r in terminals.load_curated() if r["id"] in IDS]
    net = routes.build(rows)
    base = {
        "params": model.build_params(),
        "terminals": model.model_terminals(rows),
        "routes": {k: {kk: v[kk] for kk in ("nm", "chokepoints", "controls", "via")}
                   for k, v in net["routes"].items()},
        "pairs": net["pairs"],
        "prices": {"asia": 12.0, "europe": 10.5, "henry_hub": 3.0},
        "charter": {"atlantic": 60000.0, "pacific": 60000.0},
        "controls": model.open_controls(net["controls"]),
    }

    def case(name, **changes):
        c = copy.deepcopy(base)
        for key, value in changes.items():
            if key == "controls":
                for ctl, state in value.items():
                    c["controls"][ctl].update(state)
            else:
                c[key] = value
        return {"name": name, "inputs": c}

    closed = {"status": "closed"}
    cases = [
        case("baseline"),
        case("panama_closed", controls={"panama": closed}),
        case("suez_closed", controls={"suez_red_sea": closed}),
        case("hormuz_closed", controls={"hormuz": closed}),
        case("malacca_closed", controls={"malacca": closed}),
        case("panama_and_suez_closed", controls={"panama": closed, "suez_red_sea": closed}),
        case("panama_restricted", controls={"panama": {"status": "restricted", "delay_days": 5.0, "transit_probability": 0.5}}),
        case("hormuz_restricted", controls={"hormuz": {"status": "restricted", "delay_days": 2.0, "transit_probability": 0.4}}),
        case("high_charter", charter={"atlantic": 150000.0, "pacific": 120000.0}),
        case("europe_premium", prices={"asia": 10.0, "europe": 14.0, "henry_hub": 3.0}),
        case("no_henry_hub", prices={"asia": 12.0, "europe": 10.5, "henry_hub": None}),
    ]
    config.write_json(Path(__file__).with_name("model_inputs.json"), {"cases": cases}, compact=True)
    print(f"wrote {len(cases)} cases")


if __name__ == "__main__":
    main()
