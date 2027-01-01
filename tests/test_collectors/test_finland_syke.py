"""Offline tests for the Syke Hydrologiarajapinta collector (#918)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from aquascope.collectors.finland_syke import FinlandSykeCollector, _ddmmss, _parse_day
from aquascope.schemas.water_data import DataSource, StreamflowReading, WaterLevelReading

PLACE_Q = {
    "Paikka_Id": 963,
    "Suure_Id": 2,
    "Nro": "0408900",
    "Nimi": "Kermajärvi - luusua",
    "KoordLat": "622343",
    "KoordLong": "284520",
    "KuntaNimi": "Heinävesi",
    "VesalNimi": "Kermajärven a",
    "PaaVesalNimi": "Vuoksi",
}

PLACE_W = {
    "Paikka_Id": 1875,
    "Suure_Id": 1,
    "Nro": "0408900",
    "Nimi": "Kermajärvi, Kerma, ylä",
    "KoordLat": "622343",
    "KoordLong": "284520",
    "KuntaNimi": "Heinävesi",
    "VesalNimi": "Kermajärven a",
}

VIRTAAMA_ROWS = {
    "value": [
        {
            "Paikka_Id": 963,
            "Aika": "2026-12-01T00:00:00",
            "Arvo": "85.74",
            "ArvoMin": None,
            "ArvoMax": None,
            "Lippu_id": None,
            "huomautus": None,
        },
        {
            "Paikka_Id": 963,
            "Aika": "2026-12-30T00:00:00",
            "Arvo": "92.56",
            "Lippu_id": 108,
            "huomautus": None,
        },
        {
            "Paikka_Id": 963,
            "Aika": "2026-12-31T00:00:00",
            "Arvo": None,
            "Lippu_id": None,
        },
    ]
}

VEDENKORKEUS_ROWS = {
    "value": [
        {
            "Paikka_Id": 1875,
            "Aika": "2026-12-01T00:00:00",
            "Arvo": 11011,
            "Lippu_id": None,
        }
    ]
}


def _client_for_places(*pages):
    client = MagicMock()

    def get_json(path, params=None, headers=None):
        params = params or {}
        if path == "Paikka":
            filt = params.get("$filter", "")
            skip = int(params.get("$skip") or 0)
            if "Suure_Id eq 2" in filt:
                rows = [PLACE_Q]
            elif "Suure_Id eq 1" in filt:
                rows = [PLACE_W]
            else:
                rows = [PLACE_Q, PLACE_W]
            return {"value": rows[skip:]}
        if path == "Virtaama":
            return VIRTAAMA_ROWS
        if path == "Vedenkorkeus":
            return VEDENKORKEUS_ROWS
        raise AssertionError(path)

    client.get_json.side_effect = get_json
    return client


class TestFinlandSykeStations:
    def test_keeps_station_number_as_text_and_uses_paikka_id(self):
        collector = FinlandSykeCollector(client=_client_for_places())
        stations = collector.stations()
        by_id = {s.station_id: s for s in stations}
        assert set(by_id) == {"963", "1875"}
        discharge = by_id["963"]
        assert discharge.extra["nro"] == "0408900"
        assert discharge.variables == ("discharge",)
        assert discharge.country == "FIN"
        assert discharge.latitude == pytest.approx(62 + 23 / 60 + 43 / 3600)
        assert discharge.longitude == pytest.approx(28 + 45 / 60 + 20 / 3600)
        assert by_id["1875"].variables == ("water_level",)
        assert by_id["1875"].extra["nro"] == "0408900"

    def test_variable_and_bbox_filters(self):
        collector = FinlandSykeCollector(client=_client_for_places())
        only_q = collector.stations(variable="discharge")
        assert [s.station_id for s in only_q] == ["963"]
        empty = collector.stations(bbox=(0.0, 0.0, 1.0, 1.0))
        assert empty == []


class TestFinlandSykeFetch:
    def test_requires_station_id(self):
        collector = FinlandSykeCollector(client=MagicMock())
        with pytest.raises(ValueError, match="station_id"):
            collector.fetch_raw()

    def test_resolves_station_number_and_pages_discharge(self):
        client = _client_for_places()
        collector = FinlandSykeCollector(client=client)
        rows = collector.fetch_raw(station_id="0408900", start_date="2026-12-01", end_date="2026-12-31")
        assert len(rows) == 3
        virtaama = [c for c in client.get_json.call_args_list if c.args[0] == "Virtaama"]
        assert virtaama
        filt = virtaama[0].kwargs["params"]["$filter"]
        assert "Paikka_Id eq 963" in filt
        assert "datetime'2026-12-01T00:00:00'" in filt
        assert virtaama[0].kwargs["headers"]["Accept"] == "application/json"

    def test_water_level_uses_vedenkorkeus(self):
        client = _client_for_places()
        collector = FinlandSykeCollector(client=client)
        rows = collector.fetch_raw(
            station_id="1875",
            start_date="2026-12-01",
            end_date="2026-12-02",
            variable="water_level",
        )
        assert rows[0]["_variable"] == "water_level"
        assert any(c.args[0] == "Vedenkorkeus" for c in client.get_json.call_args_list)


class TestFinlandSykeNormalise:
    def test_discharge_and_incomplete_flag(self):
        collector = FinlandSykeCollector(client=_client_for_places())
        raw = collector.fetch_raw(station_id="963", start_date="2026-12-01", end_date="2026-12-31")
        readings = collector.normalise(raw)
        assert len(readings) == 2
        first = readings[0]
        assert isinstance(first, StreamflowReading)
        assert first.source == DataSource.FINLAND_SYKE
        assert first.discharge_cms == 85.74
        assert first.station_id == "963"
        assert first.reading_datetime.isoformat() == "2026-12-01T00:00:00"
        assert first.location is not None
        flagged = readings[1]
        assert flagged.quality_raw == "108"
        assert "108" in (flagged.remark or "")
        assert flagged.discharge_cms == 92.56

    def test_water_level_cm_to_m(self):
        collector = FinlandSykeCollector(client=_client_for_places())
        raw = collector.fetch_raw(
            station_id="1875", start_date="2026-12-01", end_date="2026-12-01", variable="water_level"
        )
        readings = collector.normalise(raw)
        assert len(readings) == 1
        level = readings[0]
        assert isinstance(level, WaterLevelReading)
        assert level.water_level == pytest.approx(110.11)
        assert level.unit == "m"


class TestFinlandSykeHelpers:
    def test_ddmmss_longitude_without_leading_zero(self):
        assert _ddmmss("284520", longitude=True) == pytest.approx(28 + 45 / 60 + 20 / 3600)
        assert _ddmmss("622343", longitude=False) == pytest.approx(62 + 23 / 60 + 43 / 3600)

    def test_parse_day_keeps_calendar_date(self):
        stamp = _parse_day("2026-12-01T00:00:00")
        assert stamp.tzinfo is None
        assert stamp.day == 1
