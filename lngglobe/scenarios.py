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


def evaluate_month(ctx, month, controls):
    return model.evaluate(model.inputs_for(month, ctx["network"], ctx["terminals"], ctx["params"],
                                           ctx["prices"], ctx["freight"], controls=controls))


def report(ctx, month, defs):
    base = evaluate_month(ctx, month, model.open_controls(ctx["network"]["control_names"]))
    out = {}
    for sid, d in defs.items():
        scn = evaluate_month(ctx, month, d["controls"])
        out[sid] = dict(compare(base, scn), label=d["label"], controls=d["controls"])
    return out


def flip_history(ctx, defs, months=None):
    """{scenario: {origin: months in which the scenario flips the arb sign}}."""
    names = ctx["network"]["control_names"]
    out = {sid: {} for sid in defs}
    for month in months or sorted(ctx["prices"]):
        base = evaluate_month(ctx, month, model.open_controls(names))
        for sid, d in defs.items():
            for oid, o in compare(base, evaluate_month(ctx, month, d["controls"]))["origins"].items():
                if o["flipped"]:
                    out[sid].setdefault(oid, []).append(month)
    return out


def replay_report(ctx, replays):
    """Each replay evaluated for every month of its window with that month's prices."""
    names = ctx["network"]["control_names"]
    all_months = sorted(ctx["prices"])
    out = {}
    for sid, d in replays.items():
        end = d.get("end_month") or all_months[-1]
        window = [m for m in all_months if d["start_month"] <= m <= end]
        months = {}
        flips = {}
        for m in window:
            c = compare(evaluate_month(ctx, m, model.open_controls(names)), evaluate_month(ctx, m, d["controls"]))
            months[m] = {
                "tonne_mile_index": c["totals"]["tonne_mile_index"],
                "knocked_out_mtpa": c["totals"]["knocked_out_mtpa"],
                "arb_flips": c["totals"]["arb_flips"],
                "arb": {o: [v["arb_base"], v["arb"]] for o, v in c["origins"].items()},
            }
            for o in c["totals"]["arb_flips"]:
                flips.setdefault(o, []).append(m)
        tm = [v["tonne_mile_index"] for v in months.values()]
        out[sid] = {
            "label": d["label"], "start_month": d["start_month"], "end_month": end,
            "months_with_prices": len(window),
            "mean_tonne_mile_index": sum(tm) / len(tm) if tm else None,
            "arb_flip_months": flips,
            "months": months,
            "source": d.get("source"),
        }
    return out


def print_replays(rep):
    print("\nHistorical replays (each month priced with its own proxies)")
    for sid, r in rep.items():
        flips = ", ".join(f"{o} {len(ms)}" for o, ms in sorted(r["arb_flip_months"].items())) or "none"
        tm = "n/a" if r["mean_tonne_mile_index"] is None else f"{r['mean_tonne_mile_index']:.1f}"
        print(f"  {r['label']:28} {r['start_month']} to {r['end_month']} ({r['months_with_prices']} months), "
              f"mean TM index {tm}, arb flips: {flips}. Source: {r['source']}")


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
    all_defs = definitions()
    defs = {k: v for k, v in all_defs.items() if not v.get("replay")}
    res = report(ctx, month, defs)
    hist = flip_history(ctx, defs)
    for sid in res:
        res[sid]["arb_flip_months"] = hist[sid]
    rep = replay_report(ctx, {k: v for k, v in all_defs.items() if v.get("replay")})
    config.write_json(config.PROCESSED / "scenarios.json",
                      rounded({"month": month, "scenarios": res, "replays": rep}))
    net = network.build()
    config.write_json(config.PROCESSED / "network.json", rounded(net))
    log.info("scenarios: %d evaluated at %s; centrality for %d closure sets",
             len(res), month, len(net["by_closed"]))
    print_report(res, month)
    print_flips(hist, defs, len(ctx["prices"]))
    print_replays(rep)
    network.print_table(net)
