import copy
import json
from pathlib import Path

import pytest

from lngglobe import model

FIXTURE = Path(__file__).parent / "fixtures" / "model_inputs.json"
CASES = {c["name"]: c["inputs"] for c in json.loads(FIXTURE.read_text())["cases"]}


def run(name, **override):
    inp = copy.deepcopy(CASES[name])
    inp.update(override)
    return inp, model.evaluate(inp)


def test_loaded_cargo_matches_documented_conversion():
    p = CASES["baseline"]["params"]
    assert p["loaded_mmbtu"] == pytest.approx(174000 * 0.98 * 23.4)


def test_boiloff_makes_delivered_smaller_than_loaded():
    _, out = run("baseline")
    for key, r in out["pairs"].items():
        assert 0.9 < r["delivered_ratio"] < 1.0, key


def test_voyage_days_match_distance_over_speed():
    inp, out = run("baseline")
    p = inp["params"]
    for key, r in out["pairs"].items():
        assert r["laden_days"] == pytest.approx(r["nm"] / (p["speed_laden_knots"] * 24))
        assert r["round_trip_days"] == pytest.approx(2 * r["laden_days"] + p["port_days"])


def test_netback_below_price_and_costs_positive():
    inp, out = run("baseline")
    for key, r in out["pairs"].items():
        assert r["shipping_cost"] > 0 and r["regas_cost"] > 0, key
        assert r["netback"] < r["price"], key


def test_netback_identity():
    inp, out = run("baseline")
    L = inp["params"]["loaded_mmbtu"]
    for key, r in out["pairs"].items():
        region = inp["params"]["regions"][next(t for t in inp["terminals"] if t["id"] == key.split("|")[1])["region"]]
        expected = r["delivered_ratio"] * (r["price"] - region["regas"]) - r["voyage_usd"] / L
        assert r["netback"] == pytest.approx(expected, abs=1e-12), key


def test_higher_charter_lowers_every_netback():
    _, low = run("baseline")
    _, high = run("high_charter")
    for key in low["pairs"]:
        assert high["pairs"][key]["netback"] < low["pairs"][key]["netback"], key


def test_panama_closure_increases_us_gulf_to_japan_days():
    _, base = run("baseline")
    _, closed = run("panama_closed")
    b, c = base["pairs"]["sabine_pass|sodegaura"], closed["pairs"]["sabine_pass|sodegaura"]
    assert b["via"] == "Panama" and c["via"] != "Panama"
    assert c["laden_days"] > b["laden_days"] + 10


def test_suez_closure_increases_qatar_to_nw_europe_days():
    _, base = run("baseline")
    _, closed = run("suez_closed")
    b, c = base["pairs"]["ras_laffan|gate"], closed["pairs"]["ras_laffan|gate"]
    assert b["via"] == "Suez" and c["via"] == "Cape"
    assert c["laden_days"] > b["laden_days"] + 10


def test_hormuz_closure_removes_qatari_supply_instead_of_rerouting():
    inp, out = run("hormuz_closed")
    qatar = out["origins"]["ras_laffan"]
    assert qatar["stranded"] and qatar["supply_factor"] == 0.0
    assert all(out["pairs"][k]["stranded"] for k in out["pairs"] if k.startswith("ras_laffan|"))
    cap = next(t["capacity_mtpa"] for t in inp["terminals"] if t["id"] == "ras_laffan")
    assert qatar["knocked_out_mtpa"] == cap
    oman = out["origins"]["qalhat"]
    assert not oman["stranded"] and oman["supply_factor"] == 1.0


def test_partial_panama_closure_sits_between_open_and_closed():
    _, base = run("baseline")
    _, part = run("panama_restricted")
    _, closed = run("panama_closed")
    key = "sabine_pass|sodegaura"
    b, p, c = base["pairs"][key], part["pairs"][key], closed["pairs"][key]
    assert c["netback"] <= p["netback"] < b["netback"]
    assert b["laden_days"] < p["laden_days"] <= c["laden_days"]


def test_partial_hormuz_closure_reduces_supply_without_fallback():
    _, out = run("hormuz_restricted")
    q = out["origins"]["ras_laffan"]
    assert q["supply_factor"] == pytest.approx(0.4)
    assert out["totals"]["knocked_out_mtpa"] > 0


def test_breakeven_spread_equalises_netbacks():
    inp, out = run("baseline")
    for oid, s in out["origins"].items():
        if s["arb"] is None:
            continue
        shifted = copy.deepcopy(inp)
        shifted["prices"]["asia"] = inp["prices"]["europe"] + s["breakeven_spread"]
        again = model.evaluate(shifted)["origins"][oid]
        assert again["arb"] == pytest.approx(0.0, abs=1e-9), oid


def test_us_arb_is_netback_minus_fob_cost():
    inp, out = run("baseline")
    s = out["origins"]["sabine_pass"]
    fob = 1.15 * inp["prices"]["henry_hub"] + 2.50
    assert s["fob_cost"] == pytest.approx(fob)
    assert s["us_arb"] == pytest.approx(s["best"]["netback"] - fob)
    assert out["origins"]["ras_laffan"]["us_arb"] is None


def test_europe_premium_flips_us_arb_west():
    _, base = run("baseline")
    _, eu = run("europe_premium")
    assert base["origins"]["sabine_pass"]["arb"] > 0
    assert eu["origins"]["sabine_pass"]["arb"] < 0
