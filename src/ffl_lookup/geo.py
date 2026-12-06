"""ZIP-centroid geography.

Distances are ZIP centroid to ZIP centroid, so they are approximate: good for
"who is within 25 miles", not for driving directions. The centroids come from
the U.S. Census Bureau ZCTA Gazetteer (a U.S. government work), which is
fetched at run time rather than bundled.
"""

from __future__ import annotations

import csv
import io
import math
import re
import zipfile
from pathlib import Path

EARTH_RADIUS_MI = 3958.7613
MILES_PER_DEG_LAT = 69.0


def haversine_mi(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in miles."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_MI * math.asin(min(1.0, math.sqrt(a)))


def bounding_box(lat: float, lon: float, radius_mi: float) -> tuple:
    """(min_lat, max_lat, min_lon, max_lon) that fully contains the circle.

    Used to narrow the SQL query before the exact haversine check. Near the
    poles the longitude span widens to the whole range.
    """
    dlat = radius_mi / MILES_PER_DEG_LAT
    min_lat, max_lat = lat - dlat, lat + dlat
    if min_lat <= -90 or max_lat >= 90:
        return (max(min_lat, -90.0), min(max_lat, 90.0), -180.0, 180.0)
    widest = max(abs(min_lat), abs(max_lat))
    dlon = math.degrees(radius_mi / (EARTH_RADIUS_MI * math.cos(math.radians(widest))))
    return (min_lat, max_lat, lon - dlon, lon + dlon)


def normalize_zip(value: str | None) -> str | None:
    """5-digit ZIP from '66101', '661010000', '66101-1234', or a value with lost leading zeros."""
    if not value:
        return None
    digits = re.sub(r"\D", "", str(value))
    if len(digits) in (3, 4):
        digits = digits.zfill(5)
    elif len(digits) in (6, 7, 8):
        digits = digits.zfill(9)
    if len(digits) in (5, 9):
        return digits[:5]
    return None


def _open_text(path: Path) -> io.TextIOBase:
    """Open a Gazetteer file that may be a plain .txt or the .zip Census ships."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".txt")]
            if not names:
                raise ValueError(f"No .txt file inside {path}")
            return io.StringIO(zf.read(names[0]).decode("utf-8-sig"))
    return open(path, encoding="utf-8-sig", newline="")  # noqa: SIM115


def read_centroids(path: str | Path):
    """Yield ``(zip5, lat, lon)`` from a Census ZCTA Gazetteer file (.txt or .zip).

    The Gazetteer is delimited with tabs or pipes, depending on the vintage, and the
    headers can carry trailing spaces, so header names are stripped.
    """
    with _open_text(Path(path)) as fh:
        first = fh.readline()
        # Older vintages are tab separated; newer ones use "|".
        delimiter = "|" if first.count("|") > first.count("\t") else "\t"
        reader = csv.reader(fh, delimiter=delimiter)
        header = [h.strip().upper() for h in next(csv.reader([first], delimiter=delimiter), [])]
        try:
            i_zip = header.index("GEOID")
            i_lat = header.index("INTPTLAT")
            i_lon = header.index("INTPTLONG")
        except ValueError as exc:
            raise ValueError(
                "Not a Census ZCTA Gazetteer file: need GEOID, INTPTLAT and INTPTLONG columns."
            ) from exc
        for row in reader:
            if len(row) <= max(i_zip, i_lat, i_lon):
                continue
            zip5 = normalize_zip(row[i_zip].strip())
            try:
                lat, lon = float(row[i_lat]), float(row[i_lon])
            except ValueError:
                continue
            if zip5:
                yield zip5, lat, lon
