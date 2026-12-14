"""The JS model (site/js/model.js) must match the Python reference to 1e-6.

The JS runs in V8 through the pinned mini-racer package, so no Node install
is needed locally or in CI.
"""

import json
from pathlib import Path

import pytest
from py_mini_racer import MiniRacer

from lngglobe import model, scenarios

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "model_inputs.json"
CASES = json.loads(FIXTURE.read_text())["cases"]
TOL = 1e-6


@pytest.fixture(scope="module")
def js():
    ctx = MiniRacer()
    ctx.eval((ROOT / "site" / "js" / "model.js").read_text())
    return ctx


def js_call(ctx, fn, *args):
    payload = ", ".join(json.dumps(a) for a in args)
    return json.loads(ctx.eval(f"JSON.stringify(LNGModel.{fn}({payload}))"))


def assert_same(py, js_val, path="$"):
    if isinstance(py, dict):
        assert isinstance(js_val, dict), path
        assert set(py) == set(js_val), f"{path}: keys {sorted(set(py) ^ set(js_val))}"
        for k in py:
            assert_same(py[k], js_val[k], f"{path}.{k}")
    elif isinstance(py, list):
        assert isinstance(js_val, list) and len(py) == len(js_val), path
        for i, (a, b) in enumerate(zip(py, js_val)):
            assert_same(a, b, f"{path}[{i}]")
    elif isinstance(py, bool) or py is None or isinstance(py, str):
        assert py == js_val, f"{path}: {py!r} != {js_val!r}"
    else:
        assert isinstance(js_val, (int, float)) and not isinstance(js_val, bool), path
        assert abs(py - js_val) <= TOL, f"{path}: {py} != {js_val}"


def roundtrip(obj):
    """What Python's output looks like after JSON (tuples to lists, etc.)."""
    return json.loads(json.dumps(obj))


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_evaluate_parity(js, case):
    py = roundtrip(model.evaluate(case["inputs"]))
    assert_same(py, js_call(js, "evaluate", case["inputs"]))


@pytest.mark.parametrize("case", CASES[1:], ids=[c["name"] for c in CASES[1:]])
def test_compare_parity(js, case):
    base = model.evaluate(CASES[0]["inputs"])
    scn = model.evaluate(case["inputs"])
    py = roundtrip(scenarios.compare(base, scn))
    assert_same(py, js_call(js, "compare", roundtrip(base), roundtrip(scn)))


def test_candidates_parity(js):
    pairs = CASES[0]["inputs"]["pairs"]
    for key, blocked in pairs.items():
        for closed in ([], ["panama"], ["hormuz"], ["panama", "suez_red_sea"]):
            from lngglobe import routes
            assert routes.candidates(blocked, closed) == js_call(js, "candidates", blocked, closed), key
