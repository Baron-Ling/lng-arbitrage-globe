from lngglobe import terminals


def test_curated_terminals_are_valid():
    rows = terminals.load_curated()
    exports = terminals.by_type(rows, "export")
    imports = terminals.by_type(rows, "import")
    assert len(exports) >= 8 and len(imports) >= 10
    assert {r["region"] for r in imports} == {"nw_europe", "japan_korea", "china", "india"}


def test_gem_loader_is_optional(isolated):
    curated = terminals.load_curated()
    assert terminals.load_gem(curated) == []


def test_gem_loader_adds_and_dedupes(isolated):
    from lngglobe import config
    (config.MANUAL / "ggit_lng.csv").write_text(
        "TerminalName,FacilityType,Status,Country,Latitude,Longitude,CapacityInMtpa\n"
        "Sabine Pass LNG,Export,Operating,United States,29.70,-93.85,5\n"
        "Cameron LNG,Export,Operating,United States,29.80,-93.33,5\n"
        "Cameron LNG,Export,Operating,United States,29.80,-93.33,5\n"
        "Cameron LNG,Export,Operating,United States,29.80,-93.33,5\n"
        "Tiny LNG,Import,Operating,India,20.0,70.0,0.5\n"
        "Planned LNG,Import,Proposed,India,19.0,72.0,5\n"
    )
    extra = terminals.load_gem(terminals.load_curated())
    assert [t["id"] for t in extra] == ["gem_cameron_lng"]
    assert extra[0]["capacity_mtpa"] == 15.0
    assert "CC BY 4.0" in extra[0]["source"]
