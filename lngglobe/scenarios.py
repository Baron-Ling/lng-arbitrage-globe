"""Knockout scenarios: evaluate each against the all-open baseline.

For each scenario (config/scenarios.yaml, plus every pair of closed controls)
the model runs for the reference month with default assumptions and reports:
voyage-day and shipping-cost changes per route, which arbs flip sign, supply
knocked out, and a tonne-mile index against baseline. Chokepoint centrality
for each set of closed controls comes from network.py.
"""

import itertools

from . import config, model, network
from .config import log

PAIR_FIELDS = ("laden_days", "round_trip_days", "shipping_cost", "netback")


def control_state(name, value, defaults):
    if isinstance(value, str):
        value = {"status": value}
    state = {"status": value["status"], "delay_days": 0.0, "transit_probability": 1.0}
    if value["status"] == "restricted":
        d = defaults[name]
        state["delay_days"] = float(value.get("delay_days", d["delay_days"]))
        state["transit_probability"] = float(value.get("transit_probability", d["transit_probability"]))
    elif value["status"] == "closed":
        state["transit_probability"] = 0.0
    elif value["status"] != "open":
        raise ValueError(f"{name}: unknown status {value['status']}")
    return state


def definitions():
    """{id: {label, controls: {name: state}, month (optional)}} in a fixed order."""
    cfg = config.load_yaml("scenarios.yaml")
    names = sorted(config.load_yaml("chokepoints.yaml")["controls"])
    defaults = cfg["restricted_defaults"]
    specs = dict(cfg["scenarios"])
    if cfg.get("pairwise_closures"):
        labels = config.load_yaml("chokepoints.yaml")["controls"]
        for a, b in itertools.combinations(names, 2):
            specs[f"{a}+{b}_closed"] = {
                "label": f"{labels[a]['label']} + {labels[b]['label']} closed",
                "controls": {a: "closed", b: "closed"},
            }
    for rid, r in (cfg.get("replays") or {}).items():
        specs[rid] = dict(r, replay=True)
    out = {}
    for sid, spec in specs.items():
        controls = model.open_controls(names)
        for name, value in (spec.get("controls") or {}).items():
            if name not in controls:
                raise ValueError(f"scenario {sid}: unknown control {name}")
            controls[name] = control_state(name, value, defaults)
        out[sid] = {k: v for k, v in spec.items() if k != "controls"}
        out[sid]["controls"] = controls
    return out


def sign(x):
    return 0 if x is None or x == 0 else (1 if x > 0 else -1)


def compare(base, scn):
    pairs = {}
    for key, b in base["pairs"].items():
        s = scn["pairs"][key]
        if s["stranded"]:
            pairs[key] = {"stranded": True, "via_base": b["via"]}
            continue
        d = {f"d_{f}": s[f] - b[f] for f in PAIR_FIELDS}
        d.update(stranded=False, via_base=b["via"], via=s["via"],
                 supply_factor=s["supply_factor"], transit_probability=s["transit_probability"])
        pairs[key] = d
    origins = {}
    for oid, b in base["origins"].items():
        s = scn["origins"][oid]
        origins[oid] = {
            "arb_base": b["arb"], "arb": s["arb"],
            "flipped": sign(b["arb"]) != sign(s["arb"]) and s["arb"] is not None and b["arb"] is not None,
            "best_base": b["best"]["region"] if b["best"] else None,
            "best": s["best"]["region"] if s["best"] else None,
            "stranded": s["stranded"],
            "supply_factor": s["supply_factor"],
            "knocked_out_mtpa": s["knocked_out_mtpa"],
        }
    tm_base = base["totals"]["tonne_miles"]
    totals = {
        "tonne_mile_index": 100.0 * scn["totals"]["tonne_miles"] / tm_base,
        "knocked_out_mtpa": scn["totals"]["knocked_out_mtpa"],
        "arb_flips": sorted(o for o, v in origins.items() if v["flipped"]),
    }
    return {"pairs": pairs, "origins": origins, "totals": totals}


def rounded(obj, places=6):
    if isinstance(obj, float):
        return round(obj, places)
    if isinstance(obj, dict):
        return {k: rounded(v, places) for k, v in obj.items()}
    if isinstance(obj, list):
        return [rounded(v, places) for v in obj]
    return obj


def report(ctx, month, defs):
    def inputs(controls):
        return model.inputs_for(month, ctx["network"], ctx["terminals"], ctx["params"],
                                ctx["prices"], ctx["freight"], controls=controls)
    base = model.evaluate(inputs(model.open_controls(ctx["network"]["control_names"])))
    out = {}
    for sid, d in defs.items():
        scn = model.evaluate(inputs(d["controls"]))
        out[sid] = dict(compare(base, scn), label=d["label"], controls=d["controls"])
    return out


def flip_history(ctx, defs):
    """{scenario: {origin: months in which the scenario flips the arb sign}} over all months."""
    names = ctx["network"]["control_names"]
    out = {sid: {} for sid in defs}
    for month in sorted(ctx["prices"]):
        def run_with(controls):
            return model.evaluate(model.inputs_for(month, ctx["network"], ctx["terminals"], ctx["params"],
                                                   ctx["prices"], ctx["freight"], controls=controls))
        base = run_with(model.open_controls(names))
        for sid, d in defs.items():
            scn = run_with(d["controls"])
            for oid, o in compare(base, scn)["origins"].items():
                if o["flipped"]:
                    out[sid].setdefault(oid, []).append(month)
    return out


def print_flips(hist, defs, n_months):
    print(f"\nArb sign flips across all {n_months} months (origin: months flipped)")
    for sid, by_origin in hist.items():
        if by_origin:
            text = ", ".join(f"{o} {len(ms)}" for o, ms in sorted(by_origin.items()))
            print(f"  {defs[sid]['label'][:40]:40} {text}")


def print_report(res, month):
    print(f"\nScenarios at {month} (default charter, all-open baseline)")
    print(f"{'scenario':42} {'TM idx':>7} {'lost mtpa':>9}  {'US-Japan d':>10} {'Qatar-NWE d':>11}  arb flips")
    for sid, r in res.items():
        us = r["pairs"]["sabine_pass|sodegaura"]
        qa = r["pairs"]["ras_laffan|gate"]
        us_d = "stranded" if us["stranded"] else f"{us['d_laden_days']:+.1f}"
        qa_d = "stranded" if qa["stranded"] else f"{qa['d_laden_days']:+.1f}"
        flips = ", ".join(r["totals"]["arb_flips"]) or "-"
        print(f"{r['label'][:42]:42} {r['totals']['tonne_mile_index']:7.1f} "
              f"{r['totals']['knocked_out_mtpa']:9.1f}  {us_d:>10} {qa_d:>11}  {flips}")


def run(args):
    ctx = model.context()
    month = max(ctx["prices"])
    defs = {k: v for k, v in definitions().items() if not v.get("replay")}
    res = report(ctx, month, defs)
    hist = flip_history(ctx, defs)
    for sid in res:
        res[sid]["arb_flip_months"] = hist[sid]
    config.write_json(config.PROCESSED / "scenarios.json", rounded({"month": month, "scenarios": res}))
    net = network.build()
    config.write_json(config.PROCESSED / "network.json", rounded(net))
    log.info("scenarios: %d evaluated at %s; centrality for %d closure sets",
             len(res), month, len(net["by_closed"]))
    print_report(res, month)
    print_flips(hist, defs, len(ctx["prices"]))
    network.print_table(net)
