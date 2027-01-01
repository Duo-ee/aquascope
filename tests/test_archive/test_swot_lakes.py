"""The GRanD-to-PLD lake index is bounded, hashed and safe to consume."""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
from pathlib import Path

import pytest

from aquascope.archive import swot_lakes as sl


def _csv(rows: list[dict[str, str]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=["lake_id", "lake_name", "p_res_id", "p_ref_area"], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


ROWS = [
    {
        "lake_id": "7421108633",
        "lake_name": "WILLOW RESERVOIR;WILLOW FLOWAGE",
        "p_res_id": "1453",
        "p_ref_area": "21.401108",
    },
    {"lake_id": "2140010723", "lake_name": "LAGO MAGGIORE", "p_res_id": "3395", "p_ref_area": "211.47"},
    {"lake_id": "2140023253", "lake_name": "no_data", "p_res_id": "3395", "p_ref_area": "0.80"},
    {"lake_id": "123", "lake_name": "short", "p_res_id": "1", "p_ref_area": "1"},
    {"lake_id": "1111111111", "lake_name": "no grand", "p_res_id": "0", "p_ref_area": "1"},
]


@pytest.fixture
def published(tmp_path, monkeypatch):
    data = _csv(ROWS)
    monkeypatch.setitem(sl.INPUT_SHA256, "D3_pld_grand_map.csv", hashlib.sha256(data).hexdigest())
    path = tmp_path / "D3_pld_grand_map.csv"
    path.write_bytes(data)
    sl.build_lake_index(path, tmp_path)
    return tmp_path


class LocalClient:
    def __init__(self, root):
        self.root = Path(root)
        self.calls = []

    def get_bytes(self, url):
        self.calls.append(url)
        return (self.root / url.removeprefix("https://archive.test/")).read_bytes()

    def get_json(self, url):
        return json.loads(self.get_bytes(url))


def test_index_keeps_valid_lakes_and_drops_fill_ids():
    rows = sl.index_rows(ROWS)
    assert [row["lake_id"] for row in rows] == ["7421108633", "2140010723", "2140023253"]
    assert rows[2]["lake_name"] is None
    assert rows[0]["grand_id"] == 1453
    assert sl.parse_grand_id("1453") == 1453
    assert sl.parse_grand_id(0) is None


def test_lookup_returns_several_lakes_largest_first(published):
    client = LocalClient(published)
    result = sl.lookup_pld_lakes(3395, base_url="https://archive.test", client=client)
    assert result["status"] == "matched"
    assert [lake["lake_id"] for lake in result["lakes"]] == ["2140010723", "2140023253"]
    assert result["lakes"][0]["ref_area_km2"] == 211.47
    json.dumps(result, allow_nan=False)
    assert all("archive.test/" in url for url in client.calls)


def test_lookup_unmatched_and_missing_grand_id(published):
    client = LocalClient(published)
    assert sl.lookup_pld_lakes(9999, base_url="https://archive.test", client=client)["status"] == "no_lake"
    assert sl.lookup_pld_lakes(None)["status"] == "no_grand_id"
    willow = sl.lookup_pld_lakes("1453", base_url="https://archive.test", client=LocalClient(published))
    assert willow["lakes"][0]["lake_id"] == "7421108633"


def test_invalid_grand_id_is_rejected():
    for value in (True, "GRAND", "14.53x", -1):
        with pytest.raises(ValueError, match="GRanD"):
            sl.lookup_pld_lakes(value)


def test_corrupt_archive_is_not_a_match(published):
    path = published / sl.ARCHIVE_PATH / sl.INDEX_NAME
    path.write_bytes(path.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="checksum"):
        sl.lookup_pld_lakes(1453, base_url="https://archive.test", client=LocalClient(published))


def test_download_failure_is_not_no_lake():
    class Unavailable:
        def get_json(self, url):
            raise RuntimeError("Archive unavailable")

    with pytest.raises(RuntimeError, match="Archive unavailable"):
        sl.lookup_pld_lakes(1453, client=Unavailable())


def test_other_source_version_is_rejected(published):
    path = published / sl.ARCHIVE_PATH / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["input_sha256"] = {"a-different-version": "hash"}
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="version"):
        sl.lookup_pld_lakes(1453, base_url="https://archive.test", client=LocalClient(published))


def test_input_version_is_pinned(tmp_path):
    path = tmp_path / "D3_pld_grand_map.csv"
    path.write_bytes(_csv(ROWS[:1]))
    with pytest.raises(ValueError, match="checksum"):
        sl.build_lake_index(path, tmp_path)


def test_published_index_round_trip_is_gzip_csv(published):
    raw = gzip.decompress((published / sl.ARCHIVE_PATH / sl.INDEX_NAME).read_bytes()).decode()
    table = list(csv.DictReader(io.StringIO(raw)))
    assert table[0]["lake_id"] == "7421108633"
    manifest = json.loads((published / sl.ARCHIVE_PATH / "manifest.json").read_text())
    assert manifest["summary"]["reservoirs_with_several_lakes"] == 1
    assert "not the full Prior Lake Database" in manifest["caveat"]
