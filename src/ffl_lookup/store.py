"""SQLite cache of the FFL list.

``build`` turns an ATF CSV plus a ZIP-centroid file into one SQLite database
(stdlib ``sqlite3``, no dependencies). The database is written to a temporary
file and swapped in atomically, so a bad download or an interrupted run never
replaces a good cache. ``search`` is read-only.
"""

from __future__ import annotations

import csv
import datetime as dt
import os
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from . import geo, licenses

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE zips (zip TEXT PRIMARY KEY, lat REAL NOT NULL, lon REAL NOT NULL);
CREATE TABLE dealers (
  id INTEGER PRIMARY KEY,
  license TEXT NOT NULL,
  license_type TEXT NOT NULL,
  expiry_code TEXT,
  name TEXT,
  business_name TEXT,
  street TEXT,
  city TEXT,
  state TEXT,
  zip TEXT,
  phone TEXT,
  mail_street TEXT,
  mail_city TEXT,
  mail_state TEXT,
  mail_zip TEXT,
  lat REAL,
  lon REAL
);
CREATE INDEX dealers_license ON dealers (license);
CREATE INDEX dealers_zip ON dealers (zip);
CREATE INDEX dealers_state ON dealers (state);
CREATE INDEX dealers_geo ON dealers (lat, lon);
"""

REQUIRED_COLUMNS = (
    "LIC_REGN",
    "LIC_DIST",
    "LIC_CNTY",
    "LIC_TYPE",
    "LIC_XPRDTE",
    "LIC_SEQN",
)


class StoreError(RuntimeError):
    """The cache is missing, unreadable, or the input was not usable."""


@dataclass
class BuildReport:
    dealers: int
    zips: int
    dealers_without_location: int
    skipped_rows: int


def format_phone(value: str | None) -> str:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) == 10:
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return digits


def _clean(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "").strip())


def build(
    db_path: str | Path,
    ffl_csv: str | Path,
    centroid_file: str | Path,
    *,
    source: str = "",
    list_code: str = "",
    min_rows: int = 1,
    now: dt.datetime | None = None,
) -> BuildReport:
    """Build (or rebuild) the cache. Raises ``StoreError`` and leaves the old cache alone."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_name(db_path.name + ".building")
    tmp.unlink(missing_ok=True)

    try:
        with closing(sqlite3.connect(tmp)) as con:
            con.executescript(SCHEMA)
            try:
                con.executemany(
                    "INSERT OR REPLACE INTO zips VALUES (?,?,?)", geo.read_centroids(centroid_file)
                )
            except ValueError as exc:
                raise StoreError(str(exc)) from exc
            n_zips = con.execute("SELECT COUNT(*) FROM zips").fetchone()[0]
            if n_zips == 0:
                raise StoreError("The ZIP-centroid file had no usable rows.")

            added, skipped = _load_dealers(con, ffl_csv)
            if added < min_rows:
                raise StoreError(
                    f"Only {added} dealers loaded (minimum {min_rows}). "
                    "Keeping the previous cache. Is this the right file?"
                )
            con.execute(
                "UPDATE dealers SET lat = (SELECT lat FROM zips WHERE zips.zip = dealers.zip),"
                " lon = (SELECT lon FROM zips WHERE zips.zip = dealers.zip)"
            )
            nowstamp = (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
            meta = {
                "schema": str(SCHEMA_VERSION),
                "built_at": nowstamp,
                "source": source or Path(str(ffl_csv)).name,
                "list_code": list_code,
                "dealer_count": str(added),
                "zip_count": str(n_zips),
            }
            con.executemany("INSERT INTO meta VALUES (?,?)", meta.items())
            missing = con.execute("SELECT COUNT(*) FROM dealers WHERE lat IS NULL").fetchone()[0]
            con.commit()
        os.replace(tmp, db_path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return BuildReport(added, n_zips, missing, skipped)


def _load_dealers(con: sqlite3.Connection, ffl_csv: str | Path) -> tuple:
    added = skipped = 0
    with open(ffl_csv, encoding="utf-8-sig", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh)
        fields = {f.strip().upper(): f for f in (reader.fieldnames or [])}
        missing = [c for c in REQUIRED_COLUMNS if c not in fields]
        if missing:
            raise StoreError(
                "This does not look like the ATF FFL list; missing columns: " + ", ".join(missing)
            )

        def col(row, name):
            key = fields.get(name)
            return row.get(key) if key else ""

        batch = []
        for row in reader:
            try:
                number = licenses.format_license(
                    col(row, "LIC_REGN"),
                    col(row, "LIC_DIST"),
                    col(row, "LIC_CNTY"),
                    col(row, "LIC_TYPE"),
                    col(row, "LIC_XPRDTE"),
                    col(row, "LIC_SEQN"),
                )
            except AttributeError:
                skipped += 1
                continue
            if not re.fullmatch(r"\d-\d\d-\d\d\d-\d\d-[0-9A-Z]{2}-\d{5}", number):
                skipped += 1
                continue
            batch.append(
                (
                    number,
                    number.split("-")[3],
                    number.split("-")[4],
                    _clean(col(row, "LICENSE_NAME")),
                    _clean(col(row, "BUSINESS_NAME")),
                    _clean(col(row, "PREMISE_STREET")),
                    _clean(col(row, "PREMISE_CITY")),
                    _clean(col(row, "PREMISE_STATE")).upper(),
                    geo.normalize_zip(col(row, "PREMISE_ZIP_CODE")),
                    format_phone(col(row, "VOICE_PHONE")),
                    _clean(col(row, "MAIL_STREET")),
                    _clean(col(row, "MAIL_CITY")),
                    _clean(col(row, "MAIL_STATE")).upper(),
                    geo.normalize_zip(col(row, "MAIL_ZIP_CODE")),
                )
            )
            added += 1
            if len(batch) >= 5000:
                _insert(con, batch)
                batch = []
        if batch:
            _insert(con, batch)
    return added, skipped


def _insert(con: sqlite3.Connection, batch: list) -> None:
    con.executemany(
        "INSERT INTO dealers (license, license_type, expiry_code, name, business_name, street,"
        " city, state, zip, phone, mail_street, mail_city, mail_state, mail_zip)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        batch,
    )


# --------------------------------------------------------------------------- search


@dataclass
class Query:
    zip: str | None = None
    radius: float | None = None
    license: str | None = None
    contains: bool = False
    name: str | None = None
    state: str | None = None
    types: tuple = ()
    limit: int = 25


class Store:
    """Read-only handle on the cache."""

    def __init__(self, db_path: str | Path):
        self.path = Path(db_path)
        if not self.path.exists():
            raise StoreError(
                f"No FFL data at {self.path}. Download the monthly list from the ATF Federal "
                "Firearms Listings page, then run `ffl-lookup update --ffl-file <file>`."
            )
        self.con = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
        self.con.row_factory = sqlite3.Row
        try:
            self.meta = dict(self.con.execute("SELECT key, value FROM meta").fetchall())
        except sqlite3.DatabaseError as exc:
            self.con.close()
            raise StoreError(f"{self.path} is not a valid ffl-lookup cache: {exc}") from exc
        if self.meta.get("schema") != str(SCHEMA_VERSION):
            self.con.close()
            raise StoreError(
                "The cache was written by a different version. Run `ffl-lookup update`."
            )

    def close(self) -> None:
        self.con.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def age_days(self, now: dt.datetime | None = None) -> float | None:
        built = self.meta.get("built_at")
        if not built:
            return None
        then = dt.datetime.strptime(built, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
        return ((now or dt.datetime.now(dt.timezone.utc)) - then).total_seconds() / 86400

    def centroid(self, zip5: str):
        row = self.con.execute("SELECT lat, lon FROM zips WHERE zip = ?", (zip5,)).fetchone()
        return (row["lat"], row["lon"]) if row else None

    def search(self, q: Query) -> tuple:
        """Return ``(rows, total)``. ``rows`` are dicts, ``total`` ignores the limit.

        Raises ``ValueError`` for input the user can fix (bad ZIP or license).
        """
        where, args = [], []
        center = None

        if q.license:
            parsed = licenses.parse_query(q.license, contains=q.contains)
            where.append("license LIKE ? ESCAPE '\\'")
            args.append(parsed.like_pattern())

        zip5 = None
        if q.zip:
            digits = re.sub(r"\D", "", q.zip)
            if len(digits) == 3 and q.radius is None:
                where.append("zip LIKE ?")
                args.append(digits + "%")
            elif len(digits) in (5, 9):
                zip5 = digits[:5]
            else:
                raise ValueError("Enter a 5-digit ZIP code (or the first 3 digits for an area).")

        if q.radius is not None:
            if not zip5:
                raise ValueError("A radius search needs a ZIP code to measure from.")
            if not 0 < q.radius <= 500:
                raise ValueError("Radius must be between 1 and 500 miles.")
            center = self.centroid(zip5)
            if not center:
                raise ValueError(f"ZIP {zip5} is not in the ZIP-centroid data.")
            lo_lat, hi_lat, lo_lon, hi_lon = geo.bounding_box(center[0], center[1], q.radius)
            where.append("lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?")
            args += [lo_lat, hi_lat, lo_lon, hi_lon]
        elif zip5:
            where.append("zip = ?")
            args.append(zip5)

        if q.name:
            needle = re.sub(r"[%_\\]", "", q.name.strip())
            if needle:
                where.append("(name LIKE ? OR business_name LIKE ?)")
                args += [f"%{needle}%", f"%{needle}%"]
        if q.state:
            if not re.fullmatch(r"[A-Za-z]{2}", q.state.strip()):
                raise ValueError("State must be a 2-letter code.")
            where.append("state = ?")
            args.append(q.state.strip().upper())
        if q.types:
            codes = [t.zfill(2) for t in q.types]
            if not all(re.fullmatch(r"\d{2}", c) for c in codes):
                raise ValueError("License types are 2-digit codes like 01 or 07.")
            where.append(f"license_type IN ({','.join('?' * len(codes))})")
            args += codes

        if not where:
            raise ValueError("Give at least one of: ZIP, radius, license number, name, state.")

        # Only fixed clause strings are joined here; every value goes through ``args``.
        sql = "SELECT * FROM dealers WHERE " + " AND ".join(where)  # noqa: S608
        rows = []
        for r in self.con.execute(sql, args):
            item = _row_to_dict(r)
            if center:
                if r["lat"] is None:
                    continue
                dist = geo.haversine_mi(center[0], center[1], r["lat"], r["lon"])
                if dist > q.radius:
                    continue
                item["distance_mi"] = round(dist, 1)
            rows.append(item)

        if center:
            rows.sort(key=lambda d: (d["distance_mi"], d["license"]))
        else:
            rows.sort(
                key=lambda d: (d["state"] or "", d["city"] or "", d["name"] or "", d["license"])
            )
        total = len(rows)
        return rows[: max(1, q.limit)], total


def _row_to_dict(r: sqlite3.Row) -> dict:
    ltype = r["license_type"]
    return {
        "license": r["license"],
        "license_type": ltype,
        "license_type_name": licenses.LICENSE_TYPES.get(ltype, "Unknown"),
        "name": r["name"],
        "business_name": r["business_name"],
        "street": r["street"],
        "city": r["city"],
        "state": r["state"],
        "zip": r["zip"],
        "phone": r["phone"],
        "mail_street": r["mail_street"],
        "mail_city": r["mail_city"],
        "mail_state": r["mail_state"],
        "mail_zip": r["mail_zip"],
        "distance_mi": None,
        "lat": r["lat"],
        "lon": r["lon"],
    }
