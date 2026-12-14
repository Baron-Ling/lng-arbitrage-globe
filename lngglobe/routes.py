"""Sea routes for every export-import pair under every set of closed controls.

For each pair and each subset of the knockout controls (chokepoints.yaml), the
shortest searoute path with those passages blocked is stored. The candidate
paths for a scenario that closes controls C are the paths for every blocked
set that contains C: that covers the direct route and its Panama, Suez and
Cape alternatives, so the cost model can pick the cheapest open one.
"""

import itertools
import json
import warnings

import searoute
from searoute.utils import distance_length

from . import config, terminals
from .config import log

UNITS = "naut"
COORD_PLACES = 3


def control_subsets(controls):
    names = sorted(controls)
    for k in range(len(names) + 1):
        yield from itertools.combinations(names, k)


def subset_key(subset):
    return "+".join(sorted(subset))


def _orient(ax, ay, bx, by, cx, cy):
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def segments_cross(p1, p2, q1, q2):
    d1 = _orient(*q1, *q2, *p1)
    d2 = _orient(*q1, *q2, *p2)
    d3 = _orient(*p1, *p2, *q1)
    d4 = _orient(*p1, *p2, *q2)
    return (d1 > 0) != (d2 > 0) and (d3 > 0) != (d4 > 0)


def unwrap(coords):
    """Make longitudes continuous: no step between points larger than 180 degrees."""
    out = [list(coords[0])]
    for lon, lat in coords[1:]:
        out.append([_near(lon, out[-1][0]), lat])
    return out


def crosses_gate(coords, gate):
    """True if the polyline crosses the gate segment.

    Longitudes are made continuous first (they can pass -180 or 180), so the
    gate is also tested shifted by 360 degrees either way.
    """
    coords = unwrap(coords)
    (g1, g2) = gate
    for shift in (-360.0, 0.0, 360.0):
        q1 = (g1[0] + shift, g1[1])
        q2 = (g2[0] + shift, g2[1])
        for a, b in zip(coords, coords[1:]):
            if segments_cross(tuple(a), tuple(b), q1, q2):
                return True
    return False


def chokepoints_on(coords, passages, chokepoints):
    passages = set(passages)
    hit = []
    for cid, cp in chokepoints.items():
        if passages & set(cp.get("passages", [])):
            hit.append(cid)
        elif "gate" in cp and crosses_gate(coords, cp["gate"]):
            hit.append(cid)
    return sorted(hit)


def via_label(cps):
    if "panama" in cps:
        return "Panama"
    if "suez" in cps:
        return "Suez"
    if "cape_of_good_hope" in cps:
        return "Cape"
    return "Direct"


def _near(lon, ref):
    """lon shifted by a multiple of 360 to lie within 180 degrees of ref."""
    return lon + 360.0 * round((ref - lon) / 360.0)


def sea_route(origin, dest, blocked):
    """Shortest open path as (coords, nautical miles), or None if every path is blocked.

    The restriction list is always passed because searoute keeps the last one
    on its cached graph. append_orig_dest is not used: with it, searoute turns
    a blocked route into a straight origin-destination line. The terminal
    points are added here instead, with longitudes kept continuous.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # "no path found" is expected for stranded pairs
        f = searoute.searoute(
            [origin["lon"], origin["lat"]], [dest["lon"], dest["lat"]],
            units=UNITS, restrictions=list(blocked), return_passages=True,
        )
    path = f["geometry"]["coordinates"]
    if not path:
        return None
    coords = ([[_near(origin["lon"], path[0][0]), origin["lat"]]] + [list(p) for p in path]
              + [[_near(dest["lon"], path[-1][0]), dest["lat"]]])
    passages = f["properties"].get("traversed_passages", [])
    return coords, distance_length(coords, units=UNITS), passages


def build(terminal_rows=None):
    cp_cfg = config.load_yaml("chokepoints.yaml")
    chokepoints = cp_cfg["chokepoints"]
    controls = cp_cfg["controls"]
    always = cp_cfg["always_restricted"]
    rows = terminal_rows or terminals.load()
    exports = terminals.by_type(rows, "export")
    imports = terminals.by_type(rows, "import")

    routes, pairs, seen = {}, {}, {}
    for o in exports:
        for d in imports:
            by_blocked = {}
            for subset in control_subsets(controls):
                blocked = always + [p for c in subset for p in controls[c]["passages"]]
                found = sea_route(o, d, blocked)
                if found is None:
                    by_blocked[subset_key(subset)] = None
                    continue
                coords, nm, passages = found
                rounded = [[round(x, COORD_PLACES), round(y, COORD_PLACES)] for x, y in coords]
                key = json.dumps(rounded)
                if key not in seen:
                    rid = f"r{len(seen):04d}"
                    seen[key] = rid
                    cps = chokepoints_on(coords, passages, chokepoints)
                    routes[rid] = {
                        "nm": round(nm, 3),
                        "chokepoints": cps,
                        "controls": sorted(c for c in controls if set(controls[c]["passages"]) & set(passages)),
                        "via": via_label(cps),
                        "coords": rounded,
                    }
                by_blocked[subset_key(subset)] = seen[key]
            pairs[f"{o['id']}|{d['id']}"] = by_blocked
    log.info("routes: %d pairs, %d distinct paths", len(pairs), len(routes))
    return {
        "units": "nautical miles",
        "controls": sorted(controls),
        "routes": routes,
        "pairs": pairs,
    }


def candidates(pair_blocked, closed):
    """Route ids open when the controls in `closed` are shut (deduplicated, sorted)."""
    closed = set(closed)
    ids = set()
    for key, rid in pair_blocked.items():
        blocked = set(key.split("+")) if key else set()
        if closed <= blocked and rid is not None:
            ids.add(rid)
    return sorted(ids)


def run(args):
    config.write_json(config.PROCESSED / "routes.json", build(), compact=True)
