import argparse

from lngglobe import ais, config


def test_without_key_nothing_is_collected(isolated, monkeypatch):
    monkeypatch.delenv(ais.KEY_ENV, raising=False)
    ais.run(argparse.Namespace(with_ais=True))
    assert not (config.SITE_DATA / "ais.json").exists()


def test_keeps_only_large_tankers():
    static, positions = {}, {}
    msgs = [
        {"MessageType": "ShipStaticData", "MetaData": {"MMSI": 1},
         "Message": {"ShipStaticData": {"Type": 84, "Name": "BIG LNG ", "Dimension": {"A": 250, "B": 45}}}},
        {"MessageType": "ShipStaticData", "MetaData": {"MMSI": 2},
         "Message": {"ShipStaticData": {"Type": 70, "Name": "BULKER", "Dimension": {"A": 250, "B": 40}}}},
        {"MessageType": "ShipStaticData", "MetaData": {"MMSI": 3},
         "Message": {"ShipStaticData": {"Type": 80, "Name": "SMALL", "Dimension": {"A": 100, "B": 20}}}},
        {"MessageType": "PositionReport", "MetaData": {"MMSI": 1, "latitude": 26.5, "longitude": 56.4, "time_utc": "t1"}},
        {"MessageType": "PositionReport", "MetaData": {"MMSI": 1, "latitude": 26.6, "longitude": 56.5, "time_utc": "t2"}},
        {"MessageType": "PositionReport", "MetaData": {"MMSI": 2, "latitude": 1.0, "longitude": 100.0}},
        {"MessageType": "PositionReport", "MetaData": {"MMSI": 3, "latitude": 1.0, "longitude": 100.0}},
        {"MessageType": "PositionReport", "MetaData": {"MMSI": 4, "latitude": 1.0, "longitude": 100.0}},
    ]
    for m in msgs:
        ais.ingest(m, static, positions)
    ships = ais.large_tankers(static, positions, ais.settings())
    assert [s["mmsi"] for s in ships] == [1]
    assert ships[0]["lat"] == 26.6 and ships[0]["length_m"] == 295 and ships[0]["name"] == "BIG LNG"


def test_one_box_per_chokepoint():
    cfg = ais.settings()
    b = ais.boxes(cfg)
    assert len(b) == len(config.load_yaml("chokepoints.yaml")["chokepoints"])
    (lat1, lon1), (lat2, lon2) = b[0]
    assert lat2 - lat1 == 2 * cfg["box_half_width_deg"]
