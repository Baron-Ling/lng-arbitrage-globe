"""Write the static site's data files to site/data/.

model.json     inputs for site/js/model.js: parameters, terminals, routes,
               monthly prices and freight, scenario presets
geometry.json  route polylines (lon, lat), keyed by route id
network.json   chokepoint centrality for every set of closed controls
scenarios.json the Python scenario report (reference month, flip history)
meta.json      sources, licences, data status and every documented assumption
land.geojson   Natural Earth land polygons for the base map
ais.json       optional live AIS positions, only with --with-ais (see ais.py)

Output depends only on the inputs: same inputs, byte-identical files.
"""

import json
import shutil

from . import config, fetch, model, process, scenarios
from .config import log


def load_processed(name):
    with open(config.PROCESSED / name, encoding="utf-8") as f:
        return json.load(f)


def model_payload(ctx):
    cp = config.load_yaml("chokepoints.yaml")
    sc = config.load_yaml("scenarios.yaml")
    a = config.assumptions()
    jogmec = {r["month"]: float(r["price_usd_mmbtu"])
              for r in process.read_csv_rows(config.PROCESSED / "jogmec_monthly.csv")}
    controls = {}
    for name, ctl in cp["controls"].items():
        hit = [c for c, v in cp["chokepoints"].items() if set(v.get("passages", [])) & set(ctl["passages"])]
        controls[name] = {"label": ctl["label"], "chokepoints": sorted(hit)}
    presets = {}
    defs = scenarios.definitions()
    for sid, d in defs.items():
        presets[sid] = {k: d[k] for k in ("label", "controls") if k in d}
        for k in ("month", "start_month", "end_month", "note", "source"):
            if k in d:
                presets[sid][k] = d[k]
        presets[sid]["replay"] = bool(d.get("replay"))
    return {
        "params": ctx["params"],
        "terminals": ctx["terminals"],
        "routes": ctx["network"]["routes"],
        "pairs": ctx["network"]["pairs"],
        "controls": controls,
        "restricted_defaults": {k: {"delay_days": v["delay_days"], "transit_probability": v["transit_probability"]}
                                for k, v in sc["restricted_defaults"].items()},
        "scenarios": presets,
        "scenario_order": list(defs),
        "prices": ctx["prices"],
        "freight": ctx["freight"],
        "jogmec": jogmec,
        "charter_default": a["charter"]["default_usd_per_day"],
        "chokepoints": {c: {"label": v["label"], "marker": v["marker"]} for c, v in cp["chokepoints"].items()},
    }


def meta_payload():
    status = load_processed("data_status.json")
    manifest = fetch.load_manifest()
    sources = {}
    for key, spec in config.load_yaml("sources.yaml")["downloads"].items():
        entry = manifest.get(key, {})
        sources[key] = {
            "description": spec["description"], "publisher": spec["publisher"],
            "licence": spec["licence"], "citation": spec["citation"], "url": spec["url"],
            "status": entry.get("status", "snapshot"),
        }
        if key in status:
            sources[key]["last_observation"] = status[key]["last_observation"]
            if status[key]["source"] == "live":
                sources[key]["retrieved"] = status[key]["retrieved_at"][:10]
    if manifest.get("land", {}).get("status") == "live":
        sources["land"]["retrieved"] = manifest["land"]["retrieved_at"][:10]
    assumptions = []
    for path, e in config.entries(config.load_yaml("assumptions.yaml")):
        assumptions.append({"name": path, "value": e["value"], "unit": e["unit"], "source": e["source"],
                            "todo": str(e["source"]).startswith("TODO") or "TODO" in str(e["source"])})
    # ais.run flips this to True after it writes ais.json, so the page knows to fetch it
    return {"sources": sources, "assumptions": assumptions, "ais": False}


def build(out_dir=None):
    out = out_dir or config.SITE_DATA
    out.mkdir(parents=True, exist_ok=True)
    (out / "ais.json").unlink(missing_ok=True)  # only present when this build collected it
    ctx = model.context()
    config.write_json(out / "model.json", model_payload(ctx), compact=True)
    geometry = {rid: r["coords"] for rid, r in load_processed("routes.json")["routes"].items()}
    config.write_json(out / "geometry.json", geometry, compact=True)
    config.write_json(out / "network.json", load_processed("network.json"), compact=True)
    report = load_processed("scenarios.json")
    slim = {sid: {k: r[k] for k in ("label", "totals", "arb_flip_months")} for sid, r in report["scenarios"].items()}
    replays = {sid: {k: r[k] for k in ("label", "start_month", "end_month", "months_with_prices",
                                        "mean_tonne_mile_index", "arb_flip_months")}
               for sid, r in report.get("replays", {}).items()}
    config.write_json(out / "scenarios.json",
                      {"month": report["month"], "scenarios": slim, "replays": replays}, compact=True)
    config.write_json(out / "meta.json", meta_payload())
    land, src = fetch.raw_or_snapshot("land")
    shutil.copyfile(land, out / "land.geojson")
    log.info("site data written to %s (land polygons from %s)", out, src)


def run(args):
    build()
    if getattr(args, "with_ais", False):
        from . import ais
        ais.run(args)
