import json

import pytest

from lngglobe import config, routes, terminals

IDS = {"sabine_pass", "ras_laffan", "qalhat", "gate", "sodegaura"}


@pytest.fixture(scope="module")
def small():
    rows = [r for r in terminals.load_curated() if r["id"] in IDS]
    return routes.build(rows)


def best_nm(data, pair, closed):
    ids = routes.candidates(data["pairs"][pair], closed)
    return min(data["routes"][i]["nm"] for i in ids) if ids else None


def test_gate_crossing_handles_continuous_longitudes():
    gate = [[20.0, -34.83], [20.0, -70.0]]
    assert routes.crosses_gate([[10.0, -40.0], [30.0, -40.0]], gate)
    assert not routes.crosses_gate([[10.0, -20.0], [30.0, -20.0]], gate)
    assert routes.crosses_gate([[-350.0, -40.0], [-330.0, -40.0]], gate)


def test_panama_closure_lengthens_us_gulf_to_japan(small):
    base = best_nm(small, "sabine_pass|sodegaura", [])
    closed = best_nm(small, "sabine_pass|sodegaura", ["panama"])
    assert 8500 < base < 10000
    assert closed > base + 4000


def test_suez_closure_lengthens_qatar_to_nw_europe(small):
    base = best_nm(small, "ras_laffan|gate", [])
    closed = best_nm(small, "ras_laffan|gate", ["suez_red_sea"])
    assert closed > base + 4000


def test_hormuz_closure_strands_gulf_supply_only(small):
    assert best_nm(small, "ras_laffan|sodegaura", ["hormuz"]) is None
    assert best_nm(small, "ras_laffan|gate", ["hormuz"]) is None
    assert best_nm(small, "qalhat|sodegaura", ["hormuz"]) is not None


def test_no_candidate_uses_a_closed_chokepoint(small):
    cps = config.load_yaml("chokepoints.yaml")
    blocked_cp = {
        name: {c for c, cp in cps["chokepoints"].items() if set(cp.get("passages", [])) & set(ctl["passages"])}
        for name, ctl in cps["controls"].items()
    }
    for pair, by_blocked in small["pairs"].items():
        for subset in routes.control_subsets(cps["controls"]):
            for rid in routes.candidates(by_blocked, subset):
                used = set(small["routes"][rid]["chokepoints"])
                for ctl in subset:
                    assert not used & blocked_cp[ctl], (pair, subset, rid)


def test_routes_are_deterministic(small):
    rows = [r for r in terminals.load_curated() if r["id"] in IDS]
    again = routes.build(rows)
    assert json.dumps(again, sort_keys=True) == json.dumps(small, sort_keys=True)
