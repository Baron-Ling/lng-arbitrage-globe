"""Optional live AIS layer from aisstream.io. Off by default.

    pip install -r requirements-ais.txt
    AISSTREAM_API_KEY=... python -m lngglobe site --with-ais

Subscribes to position and static reports in a box around each chokepoint for
a few minutes and writes site/data/ais.json, which the globe draws if present.
AIS ship types cannot separate LNG carriers from other tankers, so this keeps
tankers (types 80 to 89) of 250 m or more. Coverage is terrestrial and
crowd-sourced, so open-ocean gaps are normal.

The message field names follow the aisstream.io documentation. The endpoint
and TLS handshake were checked; parsing was not run against live data in this
repository because that needs a key.
"""

import asyncio
import json
import os
import ssl
import time
from datetime import datetime, timezone

import certifi

from . import config
from .config import log

KEY_ENV = "AISSTREAM_API_KEY"


def settings():
    return config.load_yaml("sources.yaml")["optional"]["ais"]


def boxes(cfg):
    h = cfg["box_half_width_deg"]
    out = []
    for cp in config.load_yaml("chokepoints.yaml")["chokepoints"].values():
        lon, lat = cp["marker"]
        out.append([[lat - h, lon - h], [lat + h, lon + h]])
    return out


def ingest(message, static, positions):
    """Update per-MMSI static data and latest position from one stream message."""
    kind = message.get("MessageType")
    meta = message.get("MetaData", {})
    mmsi = meta.get("MMSI")
    if mmsi is None:
        return
    if kind == "ShipStaticData":
        body = message.get("Message", {}).get("ShipStaticData", {})
        dim = body.get("Dimension", {})
        static[mmsi] = {"type": body.get("Type"), "length_m": (dim.get("A") or 0) + (dim.get("B") or 0),
                        "name": (body.get("Name") or "").strip()}
    elif kind == "PositionReport":
        positions[mmsi] = {"lat": meta.get("latitude"), "lon": meta.get("longitude"),
                           "time_utc": meta.get("time_utc"), "name": (meta.get("ShipName") or "").strip()}


def large_tankers(static, positions, cfg):
    lo, hi = cfg["tanker_types"]
    out = []
    for mmsi in sorted(positions):
        s = static.get(mmsi)
        p = positions[mmsi]
        if not s or s["type"] is None or not lo <= s["type"] <= hi or s["length_m"] < cfg["min_length_m"]:
            continue
        if p["lat"] is None or p["lon"] is None:
            continue
        out.append({"mmsi": mmsi, "name": s["name"] or p["name"], "lat": p["lat"], "lon": p["lon"],
                    "length_m": s["length_m"], "type": s["type"], "time_utc": p["time_utc"]})
    return out


async def collect(key, cfg):
    import websockets  # optional dependency, see requirements-ais.txt

    static, positions = {}, {}
    sub = {"APIKey": key, "BoundingBoxes": boxes(cfg),
           "FilterMessageTypes": ["PositionReport", "ShipStaticData"]}
    deadline = time.monotonic() + cfg["minutes"] * 60
    ctx = ssl.create_default_context(cafile=certifi.where())
    async with websockets.connect(cfg["endpoint"], ssl=ctx, open_timeout=30) as ws:
        await ws.send(json.dumps(sub))
        while time.monotonic() < deadline:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=max(1.0, deadline - time.monotonic()))
            except asyncio.TimeoutError:
                break
            ingest(json.loads(raw), static, positions)
    return static, positions


def run(args):
    key = os.environ.get(KEY_ENV)
    if not key:
        log.warning("--with-ais given but %s is not set; skipping the AIS layer", KEY_ENV)
        return
    try:
        import websockets  # noqa: F401
    except ImportError:
        log.warning("websockets is not installed; pip install -r requirements-ais.txt")
        return
    cfg = settings()
    log.info("AIS: listening for %s minutes around %d chokepoints", cfg["minutes"], len(boxes(cfg)))
    static, positions = asyncio.run(collect(key, cfg))
    ships = large_tankers(static, positions, cfg)
    config.write_json(config.SITE_DATA / "ais.json", {
        "collected_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "minutes": cfg["minutes"], "filter": f"AIS types {cfg['tanker_types'][0]}-{cfg['tanker_types'][1]}, "
                                             f"length {cfg['min_length_m']} m or more",
        "ships": ships,
    })
    meta_path = config.SITE_DATA / "meta.json"
    meta = json.loads(meta_path.read_text())
    meta["ais"] = True
    config.write_json(meta_path, meta)
    log.info("AIS: %d large tankers from %d position reports", len(ships), len(positions))
