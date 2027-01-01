"""Build and read a GRanD-to-PLD lake index for SWOT reservoir cards (#788).

The Archive dam cells carry GRanD IDs. SWOT Prior Lake observations are keyed by
PLD lake ID, and Hydrocron PriorLake queries need that lake ID. This index is the
reverse lookup. It is built from a pinned LakeSP Version D extract that already
carries ``p_res_id``; it is not the full Prior Lake Database. A match is not
evidence that SWOT observed the lake in a requested window.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import math
import re
import zipfile
from pathlib import Path
from typing import Any, cast
from urllib.request import urlopen

from aquascope.archive.publish import DEFAULT_REPO_ID
from aquascope.utils.http_client import CachedHTTPClient

ARCHIVE_PATH = "swot/pld-grand"
INDEX_NAME = "lakes.csv.gz"
ZIP_URL = "https://zenodo.org/api/records/23608334/files/reservoir_flood_retention_v1.0_public.zip/content"
ZIP_MEMBER = "dataset/D3_pld_grand_map.csv"
INPUT_SHA256 = {
    "reservoir_flood_retention_v1.0_public.zip": "e9b623b97418e896b87409c840ac52ed42559bc31bca43a35bbe3d88493145cc",
    "D3_pld_grand_map.csv": "bd8c913e2612fbd19326a8b1d9fd757109edb1d8cbd2dd8169d4a71860764009",
}
FILL = -999999999999
CAVEAT = (
    "GRanD-to-PLD lookup from a LakeSP Version D extract that carried p_res_id, "
    "not the full Prior Lake Database. Only river-connected PLD lakes in that "
    "extract are listed. A match does not establish SWOT observation availability "
    "or quality. Water level and area are not storage or discharge."
)
SOURCES = {
    "lakesp_extract": {
        "doi": "10.5281/zenodo.23608334",
        "url": ZIP_URL,
        "file": ZIP_MEMBER,
        "licence": "CC-BY-4.0",
        "licence_url": "https://creativecommons.org/licenses/by/4.0/",
        "attribution": (
            "LakeSP Version D PriorLake extract with p_res_id, from the dataset "
            'for "Reservoirs worldwide retain only about one third of flood inflows"'
        ),
        "compatible_collection": "SWOT_L2_HR_LakeSP_D",
    },
    "pld": {
        "version": "operational PLD used by LakeSP Version D",
        "licence": "Etalab-2.0",
        "attribution": "SWOT Prior Lake Database (Wang et al. 2025), CNES / Hydroweb.next",
        "publication": "https://doi.org/10.1029/2023WR036896",
    },
    "grand": {
        "version": "v1.3",
        "licence": "CC-BY-4.0",
        "attribution": "GRanD v1.3 reservoir IDs as carried by GDW / PLD p_res_id",
    },
}


def _check_hash(data: bytes, expected: str, name: str) -> None:
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"{name}: checksum mismatch; do not mix input or archive versions")


def parse_grand_id(value: Any) -> int | None:
    """Return a positive GRanD ID, or None when the dam is not in GRanD."""
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        try:
            number = int(float(value))
        except (TypeError, ValueError):
            return None
    return number if number > 0 else None


def _lake_id(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text if re.fullmatch(r"\d{10}", text) else None


def _finite(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number == FILL:
        return None
    return number


def _name(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return None if not text or text == "no_data" else text


def index_rows(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep one row per PLD lake that carries a GRanD ID, largest area first within a reservoir."""
    lakes: dict[str, dict[str, Any]] = {}
    for record in records:
        lake_id = _lake_id(record.get("lake_id"))
        grand_id = parse_grand_id(record.get("p_res_id", record.get("res_id", record.get("grand_id"))))
        if lake_id is None or grand_id is None:
            continue
        lakes[lake_id] = {
            "grand_id": grand_id,
            "lake_id": lake_id,
            "lake_name": _name(record.get("lake_name", record.get("names"))),
            "ref_area_km2": _finite(record.get("p_ref_area", record.get("ref_area_km2"))),
        }
    rows = list(lakes.values())
    rows.sort(
        key=lambda row: (
            row["grand_id"],
            -(row["ref_area_km2"] if row["ref_area_km2"] is not None else -1),
            row["lake_id"],
        )
    )
    return rows


def _write_archive(out: str | Path, rows: list[dict[str, Any]]) -> dict[str, Any]:
    folder = Path(out) / ARCHIVE_PATH
    folder.mkdir(parents=True, exist_ok=True)
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer, fieldnames=["grand_id", "lake_id", "lake_name", "ref_area_km2"], lineterminator="\n"
    )
    writer.writeheader()
    for row in rows:
        writer.writerow(
            {
                "grand_id": row["grand_id"],
                "lake_id": row["lake_id"],
                "lake_name": row["lake_name"] or "",
                "ref_area_km2": "" if row["ref_area_km2"] is None else row["ref_area_km2"],
            }
        )
    compressed = io.BytesIO()
    with gzip.GzipFile(fileobj=compressed, mode="wb", filename="", mtime=0) as gz:
        gz.write(buffer.getvalue().encode("utf-8"))
    data = compressed.getvalue()
    (folder / INDEX_NAME).write_bytes(data)
    reservoirs = {row["grand_id"] for row in rows}
    multi = sum(1 for grand_id in reservoirs if sum(1 for row in rows if row["grand_id"] == grand_id) > 1)
    manifest = {
        "schema_version": 1,
        "scope": {"kind": "grand-pld", "collection": "SWOT_L2_HR_LakeSP_D"},
        "sources": SOURCES,
        "licence": "CC-BY-4.0",
        "licence_url": "https://creativecommons.org/licenses/by/4.0/",
        "caveat": CAVEAT,
        "input_sha256": INPUT_SHA256,
        "files": {INDEX_NAME: {"rows": len(rows), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}},
        "summary": {"lakes": len(rows), "reservoirs": len(reservoirs), "reservoirs_with_several_lakes": multi},
    }
    (folder / "manifest.json").write_bytes((json.dumps(manifest, indent=2, allow_nan=False) + "\n").encode("utf-8"))
    return manifest


def download_inputs(folder: str | Path) -> Path:
    """Download the pinned LakeSP/GRanD extract and check both hashes."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    zip_path = folder / "reservoir_flood_retention_v1.0_public.zip"
    with urlopen(ZIP_URL, timeout=120) as response:  # noqa: S310 - pinned HTTPS dataset URL
        zip_bytes = response.read()
    _check_hash(zip_bytes, INPUT_SHA256["reservoir_flood_retention_v1.0_public.zip"], zip_path.name)
    zip_path.write_bytes(zip_bytes)
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
        csv_bytes = archive.read(ZIP_MEMBER)
    _check_hash(csv_bytes, INPUT_SHA256["D3_pld_grand_map.csv"], "D3_pld_grand_map.csv")
    csv_path = folder / "D3_pld_grand_map.csv"
    csv_path.write_bytes(csv_bytes)
    return csv_path


def build_lake_index(inputs: str | Path, out: str | Path) -> dict[str, Any]:
    """Build the complete GRanD-to-PLD index from the pinned extract."""
    inputs = Path(inputs)
    csv_path = inputs / "D3_pld_grand_map.csv" if inputs.is_dir() else inputs
    data = csv_path.read_bytes()
    _check_hash(data, INPUT_SHA256["D3_pld_grand_map.csv"], csv_path.name)
    records = list(csv.DictReader(io.StringIO(data.decode("utf-8"))))
    rows = index_rows(records)
    if not rows:
        raise ValueError("The lake index is empty")
    return _write_archive(out, rows)


def publish_lake_index(out: str | Path, repo_id: str = DEFAULT_REPO_ID) -> str:
    """Publish only the complete GRanD-to-PLD prefix, using the Archive uploader."""
    from aquascope.archive.publish import publish_folder

    folder = Path(out) / ARCHIVE_PATH
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    if (
        manifest.get("schema_version") != 1
        or manifest.get("input_sha256") != INPUT_SHA256
        or manifest.get("files", {}).get(INDEX_NAME, {}).get("rows", 0) < 1
    ):
        raise ValueError("Only a complete, pinned GRanD-to-PLD build can be published")
    _check_hash((folder / INDEX_NAME).read_bytes(), manifest["files"][INDEX_NAME]["sha256"], INDEX_NAME)
    return cast(
        str,
        publish_folder(
            out,
            repo_id=repo_id,
            create=False,
            allow_patterns=[f"{ARCHIVE_PATH}/{name}" for name in (INDEX_NAME, "manifest.json")],
            commit_message="Publish GRanD to SWOT Prior Lake index",
        ),
    )


def lookup_pld_lakes(
    grand_id: int | str | None,
    *,
    base_url: str = f"https://huggingface.co/datasets/{DEFAULT_REPO_ID}/resolve/main",
    client: CachedHTTPClient | None = None,
) -> dict[str, Any]:
    """Look up PLD lakes for a GRanD reservoir ID.

    ``status`` is ``matched``, ``no_lake`` or ``no_grand_id``. ``lakes`` is
    largest reference area first. Read failures propagate. No Hydrocron request
    is made.
    """
    parsed = parse_grand_id(grand_id)
    if parsed is None:
        if grand_id in (None, "", 0, "0"):
            return {"grand_id": None, "status": "no_grand_id", "lakes": [], "caveat": CAVEAT}
        raise ValueError("Expected a positive GRanD reservoir ID")
    base = f"{base_url.rstrip('/')}/{ARCHIVE_PATH}"
    owns_client = client is None
    if client is None:
        client = CachedHTTPClient(cache_dir=Path("data/cache/swot-lakes"), cache_ttl_seconds=86400, retries=1)
    try:
        manifest = client.get_json(f"{base}/manifest.json")
        if manifest.get("schema_version") != 1 or manifest.get("input_sha256") != INPUT_SHA256:
            raise ValueError("Unsupported SWOT lake index version")
        data = client.get_bytes(f"{base}/{INDEX_NAME}")
        _check_hash(data, manifest["files"][INDEX_NAME]["sha256"], INDEX_NAME)
        table = list(csv.DictReader(io.StringIO(gzip.decompress(data).decode("utf-8"))))
    finally:
        if owns_client:
            client.close()
    lakes = []
    for row in table:
        if parse_grand_id(row.get("grand_id")) != parsed:
            continue
        lake_id = _lake_id(row.get("lake_id"))
        if lake_id is None:
            raise ValueError("SWOT lake index contains an invalid lake ID")
        lakes.append(
            {
                "lake_id": lake_id,
                "lake_name": _name(row.get("lake_name")),
                "ref_area_km2": _finite(row.get("ref_area_km2")),
            }
        )
    return {
        "grand_id": parsed,
        "status": "matched" if lakes else "no_lake",
        "lakes": lakes,
        "scope": manifest.get("scope"),
        "sources": manifest.get("sources"),
        "licence": manifest.get("licence"),
        "caveat": manifest.get("caveat", CAVEAT),
        "manifest_url": f"{base}/manifest.json",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["download", "build", "publish", "lookup"])
    parser.add_argument("--inputs", type=Path, default=Path("build/swot-lake-inputs"))
    parser.add_argument("--out", type=Path, default=Path("build"))
    parser.add_argument("--repo", default=DEFAULT_REPO_ID)
    parser.add_argument("--grand-id")
    args = parser.parse_args()
    if args.command == "download":
        print(download_inputs(args.inputs))
    elif args.command == "build":
        print(json.dumps(build_lake_index(args.inputs, args.out), indent=2))
    elif args.command == "publish":
        print(publish_lake_index(args.out, args.repo))
    else:
        base = f"https://huggingface.co/datasets/{args.repo}/resolve/main"
        print(json.dumps(lookup_pld_lakes(args.grand_id, base_url=base), indent=2))


if __name__ == "__main__":
    main()
