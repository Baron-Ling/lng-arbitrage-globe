"""Terminal list: the curated CSV, optionally extended from a GEM tracker export."""

import csv
import math
import re

from . import config
from .config import log

COLUMNS = ["id", "name", "country", "type", "lat", "lon", "capacity_mtpa", "region", "source"]
EARTH_RADIUS_KM = 6371.0


def known_regions():
    a = config.assumptions()
    return {
        "export": set(a["charter"]["basin_by_export_region"]),
        "import": set(a["regions"]),
    }


def validate(rows):
    regions = known_regions()
    ids = set()
    for r in rows:
        where = r.get("id", "?")
        if r["id"] in ids:
            raise ValueError(f"duplicate terminal id {where}")
        ids.add(r["id"])
        if r["type"] not in regions:
            raise ValueError(f"{where}: type must be export or import")
        if r["region"] not in regions[r["type"]]:
            raise ValueError(f"{where}: unknown {r['type']} region {r['region']}")
        if not (-90 <= r["lat"] <= 90 and -180 <= r["lon"] <= 180):
            raise ValueError(f"{where}: bad coordinates")
        if r["capacity_mtpa"] <= 0:
            raise ValueError(f"{where}: capacity must be positive")
        if not r["source"].strip():
            raise ValueError(f"{where}: missing source")
    return rows


def parse_row(raw):
    row = {k: raw[k].strip() for k in COLUMNS}
    for k in ("lat", "lon", "capacity_mtpa"):
        row[k] = float(row[k])
    return row


def load_curated(path=None):
    path = path or config.STATIC / "terminals.csv"
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        missing = set(COLUMNS) - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"terminals.csv missing columns {sorted(missing)}")
        return validate([parse_row(r) for r in reader])


def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


def load_gem(curated, folder=None):
    """Extra terminals from a GEM Global Gas Infrastructure Tracker CSV, if present.

    Units (trains) are summed per terminal name; terminals near a curated one
    of the same type are skipped.
    """
    spec = config.load_yaml("sources.yaml")["optional"]["gem_ggit"]
    folder = folder or config.MANUAL
    files = sorted(folder.glob(spec["file_glob"])) if folder.exists() else []
    if not files:
        return []
    cols = spec["columns"]
    grouped = {}
    for path in files:
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            absent = [c for c in cols.values() if c not in (reader.fieldnames or [])]
            if absent:
                log.warning("GEM file %s lacks columns %s; skipped. Edit config/sources.yaml", path.name, absent)
                continue
            for raw in reader:
                status = raw[cols["status"]].strip().lower()
                ttype = raw[cols["type"]].strip().lower()
                region = spec["country_region"].get(raw[cols["country"]].strip())
                if status not in spec["keep_status"] or ttype not in ("export", "import") or not region:
                    continue
                try:
                    lat, lon = float(raw[cols["lat"]]), float(raw[cols["lon"]])
                    cap = float(raw[cols["capacity_mtpa"]] or 0)
                except ValueError:
                    continue
                key = (raw[cols["name"]].strip(), ttype)
                g = grouped.setdefault(key, {"lat": lat, "lon": lon, "cap": 0.0,
                                             "country": raw[cols["country"]].strip(),
                                             "region": region, "file": path.name})
                g["cap"] += cap
    out = []
    for (name, ttype), g in sorted(grouped.items()):
        if g["cap"] < spec["min_capacity_mtpa"]:
            continue
        if any(c["type"] == ttype and haversine_km(c["lat"], c["lon"], g["lat"], g["lon"]) < spec["dedupe_km"]
               for c in curated):
            continue
        tid = "gem_" + re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
        out.append({
            "id": tid, "name": name, "country": g["country"], "type": ttype,
            "lat": g["lat"], "lon": g["lon"], "capacity_mtpa": round(g["cap"], 3),
            "region": g["region"],
            "source": f"{spec['citation']} ({g['file']}), {spec['licence']}",
        })
    log.info("GEM tracker: %d extra terminals from %s", len(out), ", ".join(p.name for p in files))
    return out


def load():
    curated = load_curated()
    return validate(curated + load_gem(curated))


def by_type(rows, ttype):
    return [r for r in rows if r["type"] == ttype]
