"""Netback model. This is the reference implementation; site/js/model.js is a
line-by-line port and tests/test_parity.py checks they agree.

All $/MMBtu figures are per MMBtu loaded at the export terminal (FOB basis),
so netbacks compare directly with FOB costs.

    L = loaded MMBtu
    D = L * (1 - boiloff_per_day * laden_days)                  delivered MMBtu
    F = charter_rate * round_trip_days + canal_fees + port_costs  (USD, round voyage)
    shipping_cost = F / L + P * (1 - D / L)        boil-off valued at destination price P
    regas_cost    = regas * D / L                  regas is paid on delivered volume
    netback       = P - shipping_cost - regas_cost = (D / L) * (P - regas) - F / L

The ballast leg retraces the laden route, so canal fees and restricted-transit
delays apply on both legs.
"""

import csv
import json

from . import config, routes as routes_mod, terminals as terminals_mod
from .config import log

HOURS_PER_DAY = 24.0


# ---------------------------------------------------------------- inputs

def build_params(a=None):
    a = a or config.assumptions()
    cargo, voy = a["cargo"], a["voyage"]
    fees = {}
    for key, usd in a["canal_fees"].items():
        canal, leg, _ = key.split("_")
        fees.setdefault(canal, {})[leg] = usd
    return {
        "loaded_mmbtu": cargo["vessel_capacity_m3"] * cargo["fill_fraction"]
        * cargo["lng_density_t_per_m3"] * cargo["mmbtu_per_tonne"],
        "speed_laden_knots": voy["speed_laden_knots"],
        "speed_ballast_knots": voy["speed_ballast_knots"],
        "port_days": voy["port_days_load"] + voy["port_days_discharge"],
        "boiloff_per_day": voy["boiloff_pct_per_day"] / 100.0,
        "port_costs_usd": a["port_costs"]["load_usd"] + a["port_costs"]["discharge_usd"],
        "canal_fees": fees,
        "hh_multiplier": a["us_fob"]["henry_hub_multiplier"],
        "liquefaction_fee": a["us_fob"]["liquefaction_fee_usd_mmbtu"],
        "fob_cost_regions": list(a["fob_cost_regions"]),
        "regions": {
            name: {"price_index": r["price_index"], "regas": r["regas_usd_mmbtu"],
                   "basis": r["basis_usd_mmbtu"], "label": r["label"]}
            for name, r in a["regions"].items()
        },
    }


def model_terminals(rows=None, a=None):
    a = a or config.assumptions()
    basins = a["charter"]["basin_by_export_region"]
    out = []
    for t in rows or terminals_mod.load():
        rec = {k: t[k] for k in ("id", "name", "type", "region", "capacity_mtpa", "lat", "lon")}
        if t["type"] == "export":
            rec["basin"] = basins[t["region"]]
        out.append(rec)
    return out


def open_controls(names):
    return {c: {"status": "open", "delay_days": 0.0, "transit_probability": 1.0} for c in sorted(names)}


def read_prices():
    with open(config.PROCESSED / "prices_monthly.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    out = {}
    for r in rows:
        if r["asia_proxy"] and r["europe_proxy"]:
            out[r["month"]] = {
                "asia": float(r["asia_proxy"]),
                "europe": float(r["europe_proxy"]),
                "henry_hub": float(r["henry_hub"]) if r["henry_hub"] else None,
            }
    return out


def read_freight():
    path = config.PROCESSED / "freight_monthly.csv"
    if not path.exists():
        return {}
    out = {}
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            out[r["month"]] = {b: float(r[f"{b}_usd_day"]) for b in ("atlantic", "pacific") if r[f"{b}_usd_day"]}
    return out


def charter_for(month, freight, default):
    logged = freight.get(month, {})
    return {"atlantic": logged.get("atlantic", default), "pacific": logged.get("pacific", default)}


def load_network():
    with open(config.PROCESSED / "routes.json") as f:
        data = json.load(f)
    return {"routes": {k: {kk: v[kk] for kk in ("nm", "chokepoints", "controls", "via")}
                       for k, v in data["routes"].items()},
            "pairs": data["pairs"], "control_names": data["controls"]}


# ---------------------------------------------------------------- model

def voyage(route, params, controls):
    delay = 0.0
    for c in route["controls"]:
        if controls[c]["status"] == "restricted":
            delay += controls[c]["delay_days"]
    laden_days = route["nm"] / (params["speed_laden_knots"] * HOURS_PER_DAY) + delay
    ballast_days = route["nm"] / (params["speed_ballast_knots"] * HOURS_PER_DAY) + delay
    return laden_days, laden_days + ballast_days + params["port_days"]


def route_cost(route, price, regas, charter_rate, params, controls):
    laden_days, round_trip_days = voyage(route, params, controls)
    ratio = 1.0 - params["boiloff_per_day"] * laden_days
    canal = 0.0
    for canal_id in sorted(params["canal_fees"]):
        if canal_id in route["chokepoints"]:
            fee = params["canal_fees"][canal_id]
            canal += fee["laden"] + fee["ballast"]
    voyage_usd = charter_rate * round_trip_days + canal + params["port_costs_usd"]
    shipping = voyage_usd / params["loaded_mmbtu"] + price * (1.0 - ratio)
    regas_cost = regas * ratio
    return {
        "nm": route["nm"],
        "laden_days": laden_days,
        "round_trip_days": round_trip_days,
        "delivered_ratio": ratio,
        "canal_usd": canal,
        "voyage_usd": voyage_usd,
        "shipping_cost": shipping,
        "regas_cost": regas_cost,
        "netback": price - shipping - regas_cost,
    }


BLENDED = ("nm", "laden_days", "round_trip_days", "delivered_ratio", "canal_usd",
           "voyage_usd", "shipping_cost", "regas_cost", "netback")


def blend(primary, fallback, p):
    return {k: p * primary[k] + (1.0 - p) * fallback[k] for k in BLENDED}


def destination_price(region, prices):
    return prices[region["price_index"]] + region["basis"]


def evaluate_pair(pair_blocked, origin, dest, inp):
    params, controls, routes = inp["params"], inp["controls"], inp["routes"]
    closed = [c for c in sorted(controls) if controls[c]["status"] == "closed"]
    restricted = {c for c in controls if controls[c]["status"] == "restricted"}
    cands = routes_mod.candidates(pair_blocked, closed)
    if not cands:
        return {"stranded": True, "supply_factor": 0.0}
    region = params["regions"][dest["region"]]
    price = destination_price(region, inp["prices"])
    rate = inp["charter"][origin["basin"]]
    base = {rid: route_cost(routes[rid], price, region["regas"], rate, params, controls) for rid in cands}

    sure = [rid for rid in cands if not set(routes[rid]["controls"]) & restricted]
    fallback = None
    for rid in sure:
        if fallback is None or base[rid]["netback"] > base[fallback]["netback"]:
            fallback = rid

    best = None
    for rid in cands:
        p = 1.0
        for c in routes[rid]["controls"]:
            if c in restricted:
                p *= controls[c]["transit_probability"]
        if p >= 1.0:
            opt = dict(base[rid], supply_factor=1.0, fallback=None)
        elif fallback is not None:
            opt = dict(blend(base[rid], base[fallback], p), supply_factor=1.0, fallback=fallback)
        else:
            opt = dict(base[rid], supply_factor=p, fallback=None)
        opt.update(route=rid, via=routes[rid]["via"], transit_probability=p, stranded=False)
        if best is None or opt["netback"] > best["netback"]:
            best = opt
    best["price"] = price
    return best


def evaluate(inp):
    """Netbacks for every pair, per-origin summaries and network totals."""
    params, prices = inp["params"], inp["prices"]
    exports = [t for t in inp["terminals"] if t["type"] == "export"]
    imports = [t for t in inp["terminals"] if t["type"] == "import"]
    import_cap = sum(d["capacity_mtpa"] for d in imports)

    pairs, origins = {}, {}
    tonne_miles = 0.0
    knocked_out = 0.0
    for o in exports:
        by_region = {}
        origin_supply = 0.0
        for d in imports:
            key = o["id"] + "|" + d["id"]
            res = evaluate_pair(inp["pairs"][key], o, d, inp)
            pairs[key] = res
            if res["stranded"]:
                continue
            tonne_miles += o["capacity_mtpa"] * d["capacity_mtpa"] / import_cap * res["nm"] * res["supply_factor"]
            cur = by_region.get(d["region"])
            if cur is None or res["netback"] > cur["netback"]:
                by_region[d["region"]] = dict(res, dest=d["id"])
        summary = {"id": o["id"], "stranded": not by_region, "regions": {}}
        best_by_index = {}
        for reg in sorted(by_region):
            r = by_region[reg]
            idx = params["regions"][reg]["price_index"]
            if idx not in best_by_index or r["netback"] > best_by_index[idx]["netback"]:
                best_by_index[idx] = dict(r, region=reg)
        for reg in sorted(by_region):
            others = [by_region[x]["netback"] for x in by_region if x != reg]
            vs = by_region[reg]["netback"] - max(others) if others else 0.0
            summary["regions"][reg] = dict(by_region[reg], vs_alternative=vs)
        best = None
        for reg in sorted(by_region):
            if best is None or by_region[reg]["netback"] > best["netback"]:
                best = dict(by_region[reg], region=reg)
        summary["best"] = best
        origin_supply = best["supply_factor"] if best else 0.0
        summary["supply_factor"] = origin_supply
        summary["knocked_out_mtpa"] = o["capacity_mtpa"] * (1.0 - origin_supply)
        knocked_out += summary["knocked_out_mtpa"]

        asia, europe = best_by_index.get("asia"), best_by_index.get("europe")
        summary["best_asia"] = asia
        summary["best_europe"] = europe
        if asia and europe:
            arb = asia["netback"] - europe["netback"]
            summary["arb"] = arb
            # netback is linear in price with slope delivered_ratio, so the Asia
            # price must fall by arb / delivered_ratio to close the arb
            summary["breakeven_spread"] = prices["asia"] - prices["europe"] - arb / asia["delivered_ratio"]
        else:
            summary["arb"] = None
            summary["breakeven_spread"] = None
        if o["region"] in params["fob_cost_regions"] and prices.get("henry_hub") is not None:
            fob = params["hh_multiplier"] * prices["henry_hub"] + params["liquefaction_fee"]
            summary["fob_cost"] = fob
            summary["us_arb"] = best["netback"] - fob if best else None
        else:
            summary["fob_cost"] = None
            summary["us_arb"] = None
        origins[o["id"]] = summary

    return {
        "pairs": pairs,
        "origins": origins,
        "totals": {"tonne_miles": tonne_miles, "knocked_out_mtpa": knocked_out},
    }


# ---------------------------------------------------------------- step

def inputs_for(month, network, terminals, params, prices, freight, controls=None, charter_default=None):
    a = config.assumptions()
    default = charter_default if charter_default is not None else a["charter"]["default_usd_per_day"]
    return {
        "params": params,
        "terminals": terminals,
        "routes": network["routes"],
        "pairs": network["pairs"],
        "prices": prices[month],
        "charter": charter_for(month, freight, default),
        "controls": controls or open_controls(network["control_names"]),
    }


def context():
    """Everything the model needs, loaded once from config and data/processed."""
    return {
        "network": load_network(),
        "terminals": model_terminals(),
        "params": build_params(),
        "prices": read_prices(),
        "freight": read_freight(),
    }


def r6(x):
    return None if x is None else round(x, 6)


def baseline_rows(ctx):
    rows = []
    for month in sorted(ctx["prices"]):
        out = evaluate(inputs_for(month, ctx["network"], ctx["terminals"], ctx["params"],
                                  ctx["prices"], ctx["freight"]))
        for oid, s in out["origins"].items():
            asia, eu = s["best_asia"], s["best_europe"]
            rows.append({
                "month": month, "origin": oid,
                "asia_dest": asia["dest"] if asia else "", "asia_via": asia["via"] if asia else "",
                "asia_netback": r6(asia["netback"]) if asia else "",
                "europe_dest": eu["dest"] if eu else "", "europe_via": eu["via"] if eu else "",
                "europe_netback": r6(eu["netback"]) if eu else "",
                "arb": r6(s["arb"]), "breakeven_spread": r6(s["breakeven_spread"]),
                "fob_cost": r6(s["fob_cost"]), "us_arb": r6(s["us_arb"]),
            })
    return rows


def print_table(out, prices, month):
    print(f"\nBaseline, {month}: Asia proxy {prices['asia']:.2f}, Europe proxy {prices['europe']:.2f}, "
          f"HH {prices['henry_hub']:.2f} USD/MMBtu")
    hdr = (f"{'origin':15} {'Asia dest':11} {'via':7} {'days':>5} {'ship':>6} {'netbk':>6} | "
           f"{'EU dest':9} {'via':7} {'days':>5} {'ship':>6} {'netbk':>6} | {'arb':>6} {'b/e spr':>7} {'US arb':>7}")
    print(hdr)
    for oid, s in out["origins"].items():
        a, e = s["best_asia"], s["best_europe"]
        if s["stranded"]:
            print(f"{oid:15} stranded")
            continue
        us = f"{s['us_arb']:7.2f}" if s["us_arb"] is not None else f"{'':7}"
        print(f"{oid:15} {a['dest']:11} {a['via']:7} {a['laden_days']:5.1f} {a['shipping_cost']:6.2f} "
              f"{a['netback']:6.2f} | {e['dest']:9} {e['via']:7} {e['laden_days']:5.1f} "
              f"{e['shipping_cost']:6.2f} {e['netback']:6.2f} | {s['arb']:6.2f} {s['breakeven_spread']:7.2f} {us}")


def run(args):
    from .process import write_csv
    ctx = context()
    rows = baseline_rows(ctx)
    write_csv(config.PROCESSED / "model_baseline.csv", list(rows[0]), rows)
    latest = max(ctx["prices"])
    out = evaluate(inputs_for(latest, ctx["network"], ctx["terminals"], ctx["params"], ctx["prices"], ctx["freight"]))
    log.info("model: %d origin-months written; latest month %s", len(rows), latest)
    print_table(out, ctx["prices"][latest], latest)
