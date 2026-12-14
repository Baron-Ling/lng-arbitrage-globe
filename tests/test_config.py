from lngglobe import config


def test_every_assumption_has_unit_and_source():
    raw = config.load_yaml("assumptions.yaml")
    found = list(config.entries(raw))
    assert len(found) > 20
    for path, entry in found:
        assert entry.get("unit"), path
        assert str(entry.get("source", "")).strip(), path


def test_no_bare_numbers_outside_entries():
    """Numbers in assumptions.yaml must sit inside a documented entry."""
    def walk(node, path):
        if config.is_entry(node):
            return
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, path + (k,))
        elif isinstance(node, (int, float)) and not isinstance(node, bool):
            raise AssertionError(f"undocumented number at {'.'.join(path)}")
    walk(config.load_yaml("assumptions.yaml"), ())


def test_controls_reference_known_passages():
    cp = config.load_yaml("chokepoints.yaml")
    tagged = {p for c in cp["chokepoints"].values() for p in c.get("passages", [])}
    for name, control in cp["controls"].items():
        assert set(control["passages"]) <= tagged, name


def test_scenarios_use_known_controls():
    controls = set(config.load_yaml("chokepoints.yaml")["controls"])
    sc = config.load_yaml("scenarios.yaml")
    assert set(sc["restricted_defaults"]) == controls
    for name, s in sc["scenarios"].items():
        assert set(s["controls"]) <= controls, name
