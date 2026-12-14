import csv
import json
import urllib.error

from lngglobe import config, fetch, process


def offline_downloader(url):
    raise urllib.error.URLError("network is off")


def snapshot_rows():
    with open(config.SNAPSHOT / "prices_monthly.csv", newline="") as f:
        return list(csv.DictReader(f))


def test_network_off_falls_back_to_snapshot(isolated):
    manifest = fetch.fetch_all(downloader=offline_downloader)
    assert {e["status"] for e in manifest.values()} == {"snapshot"}
    assert all("URLError" in e["reason"] for e in manifest.values())
    assert not any(config.RAW.glob("*.csv"))

    rows, status = process.build_prices()
    assert {s["source"] for s in status.values()} == {"snapshot"}
    assert rows == snapshot_rows()


def test_manifest_records_provenance(isolated):
    fetch.fetch_all(downloader=offline_downloader)
    manifest = json.loads((config.RAW / "manifest.json").read_text())
    for entry in manifest.values():
        for key in ("url", "licence", "citation", "status"):
            assert entry[key]


def test_bad_payload_is_rejected(isolated):
    manifest = fetch.fetch_all(downloader=lambda url: b"<html>blocked</html>")
    assert {e["status"] for e in manifest.values()} == {"snapshot"}


def test_mixed_live_and_snapshot(isolated):
    """A live Henry Hub file is parsed; the other series come from the snapshot."""
    def downloader(url):
        if "DHHNGSP" in url:
            days = "".join(f"2026-11-{d:02d},{3 + d / 100:.2f}\n" for d in range(2, 30))
            return b"observation_date,DHHNGSP\n" + days.encode() + b"2026-11-30,\n"
        raise urllib.error.URLError("down")

    fetch.fetch_all(downloader=downloader)
    rows, status = process.build_prices()
    assert status["henry_hub_daily"]["source"] == "live"
    assert status["asia_lng_proxy"]["source"] == "snapshot"
    nov = next(r for r in rows if r["month"] == "2026-11")
    assert nov["henry_hub_days"] == "28"
    expected = sum(3 + d / 100 for d in range(2, 30)) / 28
    assert abs(float(nov["henry_hub"]) - expected) < 1e-4
    oct_ = next(r for r in rows if r["month"] == "2026-10")
    assert oct_["asia_proxy"] == next(r for r in snapshot_rows() if r["month"] == "2026-10")["asia_proxy"]


def test_example_freight_rows_are_ignored_by_default(isolated):
    assert process.build_freight() == []
