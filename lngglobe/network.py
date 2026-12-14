"""Chokepoint centrality on the searoute maritime network.

The graph is searoute's own marnet (about 9,700 nodes and 16,000 edges),
loaded into networkx. Betweenness is restricted to terminal pairs: for every
export-import pair the shortest path by distance is found, and a chokepoint's
score is the share of pairs (unweighted) or of capacity-weighted flow
(weighted) whose path goes through it. Flow between an origin and a
destination is the origin's capacity split across destinations in proportion
to their import capacity.

Knockouts remove the edges of closed controls and recompute. Scores stay
normalised by the baseline totals, so they compare across scenarios and
disconnected (stranded) flow shows up as a loss.

These are shortest-distance paths, a topological measure. The cost model in
model.py can choose a longer route when canal fees make it cheaper.
"""

import networkx as nx
import searoute

from . import config, routes as routes_mod, terminals as terminals_mod
from .config import log


def marnet_graph(blocked_passages):
    M = searoute.setup_M()
    G = nx.Graph()
    for u, v, data in M.edges(data=True):
        if data.get("passage") in blocked_passages:
            continue
        G.add_edge(u, v, weight=data["weight"], passage=data.get("passage"))
    return M, G


def snap(M, terminal):
    return M.kdtree.query((terminal["lon"], terminal["lat"]))


def path_chokepoints(G, path, chokepoints):
    passages = {G.edges[a, b]["passage"] for a, b in zip(path, path[1:])} - {None}
    hit = set()
    for cid, cp in chokepoints.items():
        if passages & set(cp.get("passages", [])):
            hit.add(cid)
        elif "gate" in cp and routes_mod.crosses_gate([list(n) for n in path], cp["gate"]):
            hit.add(cid)
    return hit


def flows(rows):
    exports = terminals_mod.by_type(rows, "export")
    imports = terminals_mod.by_type(rows, "import")
    total_import = sum(d["capacity_mtpa"] for d in imports)
    return {(o["id"], d["id"]): o["capacity_mtpa"] * d["capacity_mtpa"] / total_import
            for o in exports for d in imports}


def pair_paths(rows, blocked_passages):
    """{(origin, dest): node path or None} for every export-import pair."""
    M, G = marnet_graph(set(blocked_passages))
    imports = terminals_mod.by_type(rows, "import")
    out = {}
    for o in terminals_mod.by_type(rows, "export"):
        src = snap(M, o)
        _, paths = nx.single_source_dijkstra(G, src, weight="weight")
        for d in imports:
            out[(o["id"], d["id"])] = paths.get(snap(M, d))
    return G, out


def centrality(rows, closed_controls, cp_cfg=None):
    cp_cfg = cp_cfg or config.load_yaml("chokepoints.yaml")
    chokepoints, controls = cp_cfg["chokepoints"], cp_cfg["controls"]
    blocked = list(cp_cfg["always_restricted"]) + [p for c in closed_controls for p in controls[c]["passages"]]
    G, paths = pair_paths(rows, blocked)
    w = flows(rows)
    n_pairs, total_flow = len(w), sum(w.values())
    count = {c: 0 for c in chokepoints}
    flow = {c: 0.0 for c in chokepoints}
    lost_pairs, lost_flow = 0, 0.0
    for pair, path in sorted(paths.items()):
        if path is None:
            lost_pairs += 1
            lost_flow += w[pair]
            continue
        for c in path_chokepoints(G, path, chokepoints):
            count[c] += 1
            flow[c] += w[pair]
    return {
        "unweighted": {c: count[c] / n_pairs for c in sorted(chokepoints)},
        "weighted": {c: flow[c] / total_flow for c in sorted(chokepoints)},
        "disconnected_pairs": lost_pairs,
        "disconnected_flow_share": lost_flow / total_flow,
    }


def build(rows=None):
    cp_cfg = config.load_yaml("chokepoints.yaml")
    rows = rows or terminals_mod.load()
    out = {}
    for subset in routes_mod.control_subsets(cp_cfg["controls"]):
        out[routes_mod.subset_key(subset)] = centrality(rows, subset, cp_cfg)
    return {
        "chokepoints": {c: cp["label"] for c, cp in cp_cfg["chokepoints"].items()},
        "by_closed": out,
    }


def print_table(data):
    base = data["by_closed"][""]
    print("\nChokepoint betweenness, share of terminal pairs / of capacity-weighted flow (baseline)")
    for c in sorted(base["weighted"], key=lambda c: -base["weighted"][c]):
        print(f"  {data['chokepoints'][c]:22} {base['unweighted'][c]:6.3f} {base['weighted'][c]:6.3f}")
