"""Paths and config loading."""

import json
import logging
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
DATA = ROOT / "data"
RAW = DATA / "raw"
STATIC = DATA / "static"
SNAPSHOT = DATA / "snapshot"
PROCESSED = DATA / "processed"
MANUAL = DATA / "manual"
SITE = ROOT / "site"
SITE_DATA = SITE / "data"

log = logging.getLogger("lngglobe")


def load_yaml(name):
    with open(CONFIG / name, encoding="utf-8") as f:
        return yaml.safe_load(f)


def is_entry(node):
    """A documented value: a dict with at least value and source."""
    return isinstance(node, dict) and "value" in node and "source" in node


def values(node):
    """Replace every {value, unit, source} entry with its bare value."""
    if is_entry(node):
        return node["value"]
    if isinstance(node, dict):
        return {k: values(v) for k, v in node.items()}
    if isinstance(node, list):
        return [values(v) for v in node]
    return node


def entries(node, path=()):
    """Yield (dotted.path, entry) for every documented value."""
    if is_entry(node):
        yield ".".join(path), node
    elif isinstance(node, dict):
        for k, v in node.items():
            yield from entries(v, path + (k,))


def assumptions():
    return values(load_yaml("assumptions.yaml"))


def write_json(path, obj, compact=False):
    """Deterministic JSON: sorted keys, fixed separators, trailing newline."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        if compact:
            json.dump(obj, f, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        else:
            json.dump(obj, f, indent=2, sort_keys=True, ensure_ascii=False)
        f.write("\n")
