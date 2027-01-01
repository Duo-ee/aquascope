"""Daily discharge and water level from Finland's Syke Hydrologiarajapinta.

The Finnish Environment Institute publishes the national hydrology archive
through an OData 1.2 service. No API key is required:

    https://rajapinnat.ymparisto.fi/api/Hydrologiarajapinta/1.2/odata/

``Virtaama`` is daily discharge in m³/s. ``Vedenkorkeus`` is daily water
level in centimetres, converted here to metres. Each observation joins to
``Paikka`` on ``Paikka_Id``. The public station number (``Nro``) is kept as
text so a leading zero survives; the same number can identify both a
discharge place and a water-level place, so ``station_id`` is ``Paikka_Id``.

``Aika`` is a calendar day with no UTC offset. The newest day is often still
incomplete (flag 108: some instantaneous values missing); the raw ``Lippu_id``
is kept on the reading.

Licence: CC BY 4.0. Terms checked 2027-01-01:
https://www.syke.fi/en/environmental-data/use-license-and-responsibilities
https://www.avoindata.fi/data/fi/dataset/hydrologiarajapinta
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import date, datetime, timedelta

from aquascope.collectors.base import BaseCollector, CollectorError
from aquascope.schemas.station import Station, in_bbox
from aquascope.schemas.water_data import (
    DataSource,
    GeoLocation,
    Quality,
    StreamflowReading,
    WaterLevelReading,
)
from aquascope.utils.http_client import CachedHTTPClient, RateLimiter

logger = logging.getLogger(__name__)

BASE_URL = "https://rajapinnat.ymparisto.fi/api/Hydrologiarajapinta/1.2/odata"
PAGE_SIZE = 500
_JSON = {"Accept": "application/json"}

# Paikka.Suure_Id: 1 = water level, 2 = discharge.
_SUURE = {1: "water_level", 2: "discharge"}
_TABLE = {"discharge": "Virtaama", "water_level": "Vedenkorkeus"}
_LIPPU_MISSING_INSTANTS = 108


def _odata_datetime(day: date) -> str:
    return f"datetime'{day.isoformat()}T00:00:00'"


def _parse_day(value: object) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("missing Aika")
    text = value.strip().replace("Z", "+00:00")
    stamp = datetime.fromisoformat(text)
    return stamp.replace(tzinfo=None) if stamp.tzinfo is None else stamp.replace(tzinfo=None)


def _ddmmss(value: object, *, longitude: bool) -> float | None:
    """Syke stores WGS84 as DDMMSS / DDDMMSS digit strings."""
    if value is None:
        return None
    digits = str(value).strip()
    if not digits.isdigit():
        return None
    digits = digits.zfill(7 if longitude else 6)
    deg, minutes, seconds = int(digits[:-4]), int(digits[-4:-2]), int(digits[-2:])
    if minutes >= 60 or seconds >= 60:
        return None
    coord = deg + minutes / 60.0 + seconds / 3600.0
    if longitude:
        return coord if -180 <= coord <= 180 else None
    return coord if -90 <= coord <= 90 else None


def _location(row: dict) -> GeoLocation | None:
    lat = _ddmmss(row.get("KoordLat"), longitude=False)
    lon = _ddmmss(row.get("KoordLong"), longitude=True)
    if lat is None or lon is None:
        return None
    return GeoLocation(latitude=lat, longitude=lon)


def _station_number(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _place_id(value: object) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    return text or None


class FinlandSykeCollector(BaseCollector):
    """Collect Syke daily river discharge and water level."""

    name = "finland_syke"

    def __init__(self, client: CachedHTTPClient | None = None) -> None:
        super().__init__(
            client
            or CachedHTTPClient(
                base_url=BASE_URL,
                rate_limiter=RateLimiter(max_calls=20, period_seconds=60),
                cache_ttl_seconds=3600,
            )
        )
        self._places: dict[str, dict] | None = None

    def _error(self, message: str, cause: Exception | None = None) -> CollectorError:
        return CollectorError(message, source=self.name, url=BASE_URL, cause=cause)

    def _get(self, path: str, params: dict | None = None) -> dict:
        try:
            payload = self.client.get_json(path, params=params, headers=_JSON)
        except (RuntimeError, ValueError) as exc:
            raise self._error(f"Syke OData request failed: {exc}", exc) from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("value"), list):
            raise self._error("Syke OData response is missing a value list")
        return payload

    def _pages(self, path: str, params: dict) -> list[dict]:
        rows: list[dict] = []
        skip = 0
        while True:
            page = self._get(path, {**params, "$top": PAGE_SIZE, "$skip": skip})
            batch = page["value"]
            rows.extend(item for item in batch if isinstance(item, dict))
            if len(batch) < PAGE_SIZE:
                return rows
            skip += PAGE_SIZE

    def _load_places(self) -> dict[str, dict]:
        if self._places is None:
            places: dict[str, dict] = {}
            for suure_id in _SUURE:
                for row in self._pages("Paikka", {"$filter": f"Suure_Id eq {suure_id}"}):
                    place_id = _place_id(row.get("Paikka_Id"))
                    if place_id:
                        places[place_id] = row
            self._places = places
        return self._places

    def stations(
        self,
        *,
        bbox: tuple[float, float, float, float] | None = None,
        variable: str | None = None,
        max_items: int | None = None,
    ) -> list[Station]:
        if variable and variable not in _TABLE:
            return []
        stations: list[Station] = []
        for place_id, row in self._load_places().items():
            suure_id = row.get("Suure_Id")
            kind = _SUURE.get(suure_id) if isinstance(suure_id, int) else None
            if kind is None:
                continue
            if variable and kind != variable:
                continue
            loc = _location(row)
            if loc is None or not in_bbox(loc.latitude, loc.longitude, bbox):
                continue
            nro = _station_number(row.get("Nro"))
            stations.append(
                Station(
                    source=self.name,
                    station_id=place_id,
                    name=(row.get("Nimi") or None),
                    latitude=loc.latitude,
                    longitude=loc.longitude,
                    variables=(kind,),
                    river=row.get("VesalNimi") or row.get("PaaVesalNimi") or None,
                    country="FIN",
                    url=f"{BASE_URL}/Paikka?$filter=Paikka_Id eq {place_id}",
                    extra={
                        "nro": nro,
                        "suure_id": row.get("Suure_Id"),
                        "municipality": row.get("KuntaNimi"),
                    },
                )
            )
            if max_items is not None and len(stations) >= max_items:
                break
        return stations

    def _resolve_place(self, station_id: str, variable: str) -> dict:
        places = self._load_places()
        known = places.get(station_id)
        if known is not None:
            suure_id = known.get("Suure_Id")
            if isinstance(suure_id, int) and _SUURE.get(suure_id) == variable:
                return known
        matches = []
        for row in places.values():
            suure_id = row.get("Suure_Id")
            if (
                _station_number(row.get("Nro")) == station_id
                and isinstance(suure_id, int)
                and _SUURE.get(suure_id) == variable
            ):
                matches.append(row)
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise ValueError(
                f"Syke station number {station_id!r} matches more than one {variable} place; use Paikka_Id"
            )
        raise ValueError(f"Unknown Syke {variable} station {station_id!r}")

    def fetch_raw(
        self,
        station_id: str | None = None,
        start_date: str | date | None = None,
        end_date: str | date | None = None,
        days: int = 30,
        variable: str = "discharge",
        **kwargs,
    ) -> list[dict]:
        if not station_id or not str(station_id).strip():
            raise ValueError("FinlandSykeCollector.fetch_raw() requires station_id (Paikka_Id or station number).")
        if variable not in _TABLE:
            raise ValueError(f"Unknown variable {variable!r}; expected 'discharge' or 'water_level'.")

        end = (
            date.today()
            if end_date is None
            else (date.fromisoformat(end_date) if isinstance(end_date, str) else end_date)
        )
        if start_date is None:
            start = end - timedelta(days=days)
        elif isinstance(start_date, str):
            start = date.fromisoformat(start_date)
        else:
            start = start_date
        if start > end:
            raise ValueError("start_date must be on or before end_date")

        place = self._resolve_place(str(station_id).strip(), variable)
        place_id = _place_id(place.get("Paikka_Id"))
        filt = f"Paikka_Id eq {place_id} and Aika ge {_odata_datetime(start)} and Aika le {_odata_datetime(end)}"
        rows = self._pages(_TABLE[variable], {"$filter": filt, "$orderby": "Aika"})
        for row in rows:
            row["_variable"] = variable
            row["_place"] = place
        return rows

    def normalise(self, raw: list[dict]) -> Sequence[StreamflowReading | WaterLevelReading]:
        readings: list[StreamflowReading | WaterLevelReading] = []
        skipped = 0
        for row in raw:
            try:
                reading = self._reading(row)
            except (TypeError, ValueError, KeyError) as exc:
                skipped += 1
                logger.debug("Syke: skipping row: %s", exc)
                continue
            if reading is None:
                skipped += 1
                continue
            readings.append(reading)
        if skipped:
            logger.warning("Syke normalise(): skipped %d/%d row(s)", skipped, len(raw))
        return readings

    def _reading(self, row: dict) -> StreamflowReading | WaterLevelReading | None:
        variable = row.get("_variable") or "discharge"
        raw_place = row.get("_place")
        place = raw_place if isinstance(raw_place, dict) else {}
        place_id = _place_id(row.get("Paikka_Id") or place.get("Paikka_Id"))
        if not place_id:
            raise ValueError("missing Paikka_Id")
        value = row.get("Arvo")
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        number = float(value)
        stamp = _parse_day(row.get("Aika"))
        loc = _location(place) if place else None
        name = place.get("Nimi") if place else None
        flag = row.get("Lippu_id")
        quality_raw = None if flag is None else str(flag)
        remark_parts = []
        nro = _station_number(place.get("Nro")) if place else None
        if nro:
            remark_parts.append(f"Nro={nro}")
        if flag == _LIPPU_MISSING_INSTANTS:
            remark_parts.append("Lippu 108: some instantaneous values missing; newest day may be incomplete")
        elif flag is not None:
            remark_parts.append(f"Lippu_id={flag}")
        if row.get("huomautus"):
            remark_parts.append(str(row["huomautus"]))
        remark = "; ".join(remark_parts) or None
        quality = Quality.PROVISIONAL if flag is not None else Quality.UNKNOWN

        if variable == "water_level":
            return WaterLevelReading(
                source=DataSource.FINLAND_SYKE,
                station_id=place_id,
                station_name=name,
                location=loc,
                reading_datetime=stamp,
                water_level=number / 100.0,
                unit="m",
                remark=remark,
                quality=quality,
                quality_raw=quality_raw,
            )
        return StreamflowReading(
            source=DataSource.FINLAND_SYKE,
            station_id=place_id,
            station_name=name,
            location=loc,
            reading_datetime=stamp,
            discharge_cms=number,
            source_type="in_situ",
            remark=remark,
            quality=quality,
            quality_raw=quality_raw,
        )
