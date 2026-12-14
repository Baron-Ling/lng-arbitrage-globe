import copy
import json
from pathlib import Path

import networkx as nx
import pytest

from lngglobe import model, network, scenarios, terminals

FIXTURE = Path(__file__).parent / "fixtures" / "model_inputs.json"
CASES = {c["name"]: c["inputs"] for c in json.loads(FIXTURE.read_text())["cases"]}


@pytest.fixture(scope="module")
def rows():
    return terminals.load_curated()


def test_path_betweenness_matches_networkx(rows):
    """For passages that are a single marnet edge, the per-pair path count must
    equal networkx's subset edge betweenness (x2: networkx halves it for
    undirected graphs)."""
    ours = network.centrality(rows, [])["unweighted"]
    M, G = network.marnet_graph({"northwest", "bering"})
    src = sorted({network.snap(M, t) for t in terminals.by_type(rows, "export")})
    dst = sorted({network.snap(M, t) for t in terminals.by_type(rows, "import")})
    eb = nx.edge_betweenness_centrality_subset(G, src, dst, normalized=False, weight="weight")
    n = len(src) * len(dst)
    for passage, cp in [("malacca", "malacca"), ("babalmandab", "bab_el_mandeb"), ("sunda", "sunda")]:
        edges = [e for e in eb if G.edges[e]["passage"] == passage]
        assert len(edges) == 1
        assert ours[cp] == pytest.approx(2 * eb[edges[0]] / n)


def test_hormuz_knockout_disconnects_gulf_flow(rows):
    res = network.centrality(rows, ["hormuz"])
    exports = terminals.by_type(rows, "export")
    gulf = sum(t["capacity_mtpa"] for t in exports if t["id"] in ("ras_laffan", "das_island"))
    assert res["disconnected_flow_share"] == pytest.approx(gulf / sum(t["capacity_mtpa"] for t in exports))
    assert res["weighted"]["hormuz"] == 0.0


def test_knockouts_shift_load_to_alternatives(rows):
    base = network.centrality(rows, [])["weighted"]
    no_suez = network.centrality(rows, ["suez_red_sea"])["weighted"]
    no_malacca = network.centrality(rows, ["malacca"])["weighted"]
    assert no_suez["cape_of_good_hope"] > base["cape_of_good_hope"] + 0.1
    assert no_malacca["sunda"] > base["sunda"] + 0.1


def test_scenario_definitions():
    defs = scenarios.definitions()
    assert "baseline" in defs and all(c["status"] == "open" for c in defs["baseline"]["controls"].values())
    pairwise = [k for k in defs if k.count("+") == 1 and k.endswith("_closed")]
    assert len(pairwise) == 6
    p = defs["panama_restricted"]["controls"]["panama"]
    assert p["status"] == "restricted" and 0 < p["transit_probability"] < 1 and p["delay_days"] > 0


def test_unknown_status_is_rejected():
    with pytest.raises(ValueError):
        scenarios.control_state("panama", "half-open", {})


def test_panama_knockout_flips_a_marginal_us_arb():
    inp = copy.deepcopy(CASES["baseline"])
    inp["prices"] = {"asia": 11.1, "europe": 10.5, "henry_hub": 3.0}
    base = model.evaluate(inp)
    inp["controls"]["panama"].update(status="closed", transit_probability=0.0)
    scn = model.evaluate(inp)
    res = scenarios.compare(base, scn)
    assert base["origins"]["sabine_pass"]["arb"] > 0
    assert res["origins"]["sabine_pass"]["flipped"]
    # with Panama shut the best Asian outlet for US cargo becomes India via Suez
    assert scn["origins"]["sabine_pass"]["best_asia"]["dest"] == "dahej"
    assert res["pairs"]["sabine_pass|sodegaura"]["d_laden_days"] > 10
    assert res["totals"]["tonne_mile_index"] > 100


def test_hormuz_report_shows_supply_knocked_out_not_reroute():
    base = model.evaluate(CASES["baseline"])
    scn = model.evaluate(CASES["hormuz_closed"])
    res = scenarios.compare(base, scn)
    assert res["pairs"]["ras_laffan|gate"] == {"stranded": True, "via_base": "Suez"}
    assert res["totals"]["knocked_out_mtpa"] == pytest.approx(77.0)
    assert res["totals"]["tonne_mile_index"] < 100
