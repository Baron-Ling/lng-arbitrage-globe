"""Same inputs must give byte-identical outputs."""

import shutil

from lngglobe import config, export, fetch, model, process, routes, scenarios, terminals

IDS = {"sabine_pass", "ras_laffan", "qalhat", "gate", "sodegaura", "dahej"}


def run_pipeline():
    fetch.fetch_all(offline=True)
    process.run(None)
    routes.run(None)
    model.run(None)
    scenarios.run(None)
    export.build()
    files = {}
    for folder in (config.RAW, config.PROCESSED, config.SITE_DATA):
        for p in sorted(folder.iterdir()):
            files[f"{folder.name}/{p.name}"] = p.read_bytes()
    return files


def test_offline_build_is_byte_identical(isolated, monkeypatch):
    rows = [r for r in terminals.load_curated() if r["id"] in IDS]
    monkeypatch.setattr(terminals, "load", lambda: rows)
    first = run_pipeline()
    for folder in (config.PROCESSED, config.SITE_DATA):
        shutil.rmtree(folder)
        folder.mkdir()
    second = run_pipeline()
    assert set(first) == set(second)
    for name in first:
        assert first[name] == second[name], name
    assert "site_data/model.json" in first and "site_data/land.geojson" in first
