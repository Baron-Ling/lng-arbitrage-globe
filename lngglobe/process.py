"""Turn raw downloads and hand-logged CSVs into monthly tables in data/processed/.

Prices: a live series is parsed from data/raw/; a series whose download
failed is taken from data/snapshot/prices_monthly.csv. data_status.json
records which was used.
"""

import csv
import json
from collections import defaultdict

from . import config, fetch
from .config import log

# raw source key -> column in prices_monthly.csv
PRICE_SERIES = {
    "henry_hub_daily": "henry_hub",
    "asia_lng_proxy": "asia_proxy",
    "europe_gas_proxy": "europe_proxy",
}
PRICE_COLUMNS = ["month", "henry_hub", "henry_hub_days", "asia_proxy", "europe_proxy"]


def fmt(x, places=4):
    return "" if x is None else f"{x:.{places}f}"


def read_fred(path):
    """[(YYYY-MM-DD, float)], skipping blank (missing) observations."""
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader)
        for date, value in reader:
            if value.strip() not in ("", "."):
                out.append((date, float(value)))
    return out


def monthly_mean(daily):
    """{YYYY-MM: (mean, number of days)} from daily observations."""
    buckets = defaultdict(list)
    for date, v in daily:
        buckets[date[:7]].append(v)
    return {m: (sum(vs) / len(vs), len(vs)) for m, vs in buckets.items()}


def read_csv_rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_csv(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(columns)
        for r in rows:
            w.writerow([r.get(c, "") for c in columns])


def build_prices():
    start = config.assumptions()["model"]["start_month"]
    manifest = fetch.load_manifest()
    snap_path = config.SNAPSHOT / "prices_monthly.csv"
    snapshot = {r["month"]: r for r in read_csv_rows(snap_path)} if snap_path.exists() else {}
    table = defaultdict(dict)
    status = {}
    for key, col in PRICE_SERIES.items():
        entry = manifest.get(key, {})
        raw = config.RAW / entry.get("file", "")
        if entry.get("status") == "live" and raw.is_file():
            obs = read_fred(raw)
            if key == "henry_hub_daily":
                for m, (mean, n) in monthly_mean(obs).items():
                    table[m]["henry_hub"] = fmt(mean)
                    table[m]["henry_hub_days"] = str(n)
            else:
                for date, v in obs:
                    table[date[:7]][col] = fmt(v)
            status[key] = {"source": "live", "last_observation": obs[-1][0],
                           "retrieved_at": entry["retrieved_at"]}
            log.info("%s: parsed live file, last observation %s", key, obs[-1][0])
        else:
            if not snapshot:
                raise SystemExit(f"{key}: no live data and no snapshot at {snap_path}")
            cols = [col, "henry_hub_days"] if col == "henry_hub" else [col]
            for m, r in snapshot.items():
                for c in cols:
                    if r.get(c):
                        table[m][c] = r[c]
            last = max(m for m, r in snapshot.items() if r.get(col))
            status[key] = {"source": "snapshot", "last_observation": last,
                           "reason": entry.get("reason", "no manifest entry")}
            log.warning("%s: using snapshot, last month %s", key, last)
    rows = [{c: table[m].get(c, "") for c in PRICE_COLUMNS} | {"month": m}
            for m in sorted(table) if m >= start]
    write_csv(config.PROCESSED / "prices_monthly.csv", PRICE_COLUMNS, rows)
    return rows, status


def build_freight():
    """Monthly average charter rates from the hand-logged weekly CSV."""
    use_examples = config.assumptions()["charter"]["use_example_freight_rows"]
    rows = read_csv_rows(config.STATIC / "freight_weekly.csv")
    buckets = defaultdict(lambda: {"atlantic": [], "pacific": []})
    skipped = 0
    for r in rows:
        if r["source_url"].strip() == "example" and not use_examples:
            skipped += 1
            continue
        b = buckets[r["date"][:7]]
        for basin in ("atlantic", "pacific"):
            v = r[f"{basin}_usd_day"].strip()
            if v:
                b[basin].append(float(v))
    out = []
    for m in sorted(buckets):
        b = buckets[m]
        out.append({
            "month": m,
            "atlantic_usd_day": fmt(sum(b["atlantic"]) / len(b["atlantic"]), 0) if b["atlantic"] else "",
            "pacific_usd_day": fmt(sum(b["pacific"]) / len(b["pacific"]), 0) if b["pacific"] else "",
            "weeks": str(max(len(b["atlantic"]), len(b["pacific"]))),
        })
    write_csv(config.PROCESSED / "freight_monthly.csv",
              ["month", "atlantic_usd_day", "pacific_usd_day", "weeks"], out)
    if skipped:
        log.info("freight: ignored %d example rows (charter.use_example_freight_rows is false)", skipped)
    log.info("freight: %d months with logged rates", len(out))
    return out


def build_jogmec():
    rows = [r for r in read_csv_rows(config.STATIC / "jogmec_spot.csv") if r.get("price_usd_mmbtu", "").strip()]
    write_csv(config.PROCESSED / "jogmec_monthly.csv", ["month", "price_usd_mmbtu", "source"], rows)
    log.info("JOGMEC overlay: %d months", len(rows))
    return rows


def run(args):
    rows, status = build_prices()
    build_freight()
    build_jogmec()
    config.write_json(config.PROCESSED / "data_status.json", status)
    full = [r for r in rows if r.get("asia_proxy") and r.get("europe_proxy") and r.get("henry_hub")]
    log.info("prices: %d months from %s to %s, %d with all three series",
             len(rows), rows[0]["month"], rows[-1]["month"], len(full))
