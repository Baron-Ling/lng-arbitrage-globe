"""Download raw inputs with provenance, falling back to the committed snapshot.

Every download in config/sources.yaml is saved to data/raw/ and described in
data/raw/manifest.json: URL, retrieval time, sha256, licence and whether the
build used the live file or the snapshot.
"""

import hashlib
import json
import shutil
import ssl
import time
import urllib.request
from datetime import datetime, timezone

import certifi

from . import config
from .config import log

TIMEOUT_S = 90
ATTEMPTS = 3
BACKOFF_S = 5
PROVENANCE_KEYS = ("url", "file", "description", "publisher", "licence", "citation")
SNAPSHOT_FILES = ("prices_monthly.csv",)


def download(url):
    """GET with retries. Uses urllib's default User-Agent: FRED's CDN rejects
    some custom ones and answers the default one."""
    ctx = ssl.create_default_context(cafile=certifi.where())
    for attempt in range(1, ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(url, timeout=TIMEOUT_S, context=ctx) as resp:
                return resp.read()
        except OSError as exc:
            if attempt == ATTEMPTS:
                raise
            log.info("download attempt %d failed (%s); retrying", attempt, exc)
            time.sleep(BACKOFF_S * attempt)


def validate(spec, body):
    if spec["kind"] == "fred_csv":
        first = body.decode("utf-8").splitlines()[0].strip()
        expected = f"observation_date,{spec['series']}"
        if first != expected:
            raise ValueError(f"header {first!r}, expected {expected!r}")
        if body.count(b"\n") < 10:
            raise ValueError("too few rows")
    elif spec["kind"] == "geojson":
        if json.loads(body).get("type") != "FeatureCollection":
            raise ValueError("not a GeoJSON FeatureCollection")
    else:
        raise ValueError(f"unknown kind {spec['kind']}")


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, sort_keys=True, ensure_ascii=False)
        f.write("\n")


def fetch_all(offline=False, downloader=download):
    """Fetch every source. Returns the manifest dict."""
    sources = config.load_yaml("sources.yaml")["downloads"]
    config.RAW.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for key, spec in sources.items():
        entry = {k: spec[k] for k in PROVENANCE_KEYS}
        target = config.RAW / spec["file"]
        if offline:
            entry.update(status="snapshot", reason="offline build")
        else:
            try:
                body = downloader(spec["url"])
                validate(spec, body)
                target.write_bytes(body)
                entry.update(
                    status="live",
                    retrieved_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    sha256=hashlib.sha256(body).hexdigest(),
                    bytes=len(body),
                )
                log.info("%s: live download, %d bytes from %s", key, len(body), spec["url"])
            except Exception as exc:  # any network or validation failure
                entry.update(status="snapshot", reason=f"{type(exc).__name__}: {exc}")
        if entry["status"] == "snapshot":
            target.unlink(missing_ok=True)
            log.warning("%s: using snapshot (%s)", key, entry["reason"])
        manifest[key] = entry
    write_json(config.RAW / "manifest.json", manifest)
    return manifest


def load_manifest():
    path = config.RAW / "manifest.json"
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def raw_or_snapshot(key):
    """Path to a raw file: the live download if this build has it, else the snapshot copy."""
    spec = config.load_yaml("sources.yaml")["downloads"][key]
    entry = load_manifest().get(key, {})
    if entry.get("status") == "live" and (config.RAW / spec["file"]).exists():
        return config.RAW / spec["file"], "live"
    return config.SNAPSHOT / spec["file"], "snapshot"


def make_snapshot(args=None):
    """Refresh data/snapshot from a build that used only live data."""
    manifest = load_manifest()
    stale = [k for k, e in manifest.items() if e.get("status") != "live"]
    if not manifest or stale:
        raise SystemExit(f"snapshot needs a fully live build; not live: {stale or 'all'}")
    config.SNAPSHOT.mkdir(parents=True, exist_ok=True)
    for name in SNAPSHOT_FILES:
        shutil.copyfile(config.PROCESSED / name, config.SNAPSHOT / name)
    sources = config.load_yaml("sources.yaml")["downloads"]
    for key, spec in sources.items():
        if spec["kind"] == "geojson":
            shutil.copyfile(config.RAW / spec["file"], config.SNAPSHOT / spec["file"])
    write_json(config.SNAPSHOT / "manifest.json", manifest)
    log.info("snapshot refreshed in %s", config.SNAPSHOT)


def run(args):
    fetch_all(offline=getattr(args, "offline", False))
