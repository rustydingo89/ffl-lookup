"""SQLite cache of the FFL list.

``build`` turns an ATF CSV plus a ZIP-centroid file into one SQLite database
(stdlib ``sqlite3``, no dependencies). The database is written to a temporary
file and swapped in atomically, so a bad download or an interrupted run never
replaces a good cache. ``search`` is read-only.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sqlite3
import zipfile
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from . import atflist, fuzzy, geo, licenses

SCHEMA_VERSION = 3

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
-- Fuzzy search: every word of the licensee name, business name and city, and the
-- character trigrams of each distinct word, so a typo still finds its word.
CREATE TABLE words (word TEXT NOT NULL, dealer_id INTEGER NOT NULL, field INTEGER NOT NULL);
CREATE TABLE grams (gram TEXT NOT NULL, word TEXT NOT NULL);
"""
INDEXES_AFTER_LOAD = """
CREATE INDEX words_word ON words (word);
CREATE INDEX grams_gram ON grams (gram);
"""

REQUIRED_COLUMNS = atflist.REQUIRED_COLUMNS
FIELD_NAME, FIELD_BUSINESS, FIELD_CITY = 0, 1, 2


class StoreError(RuntimeError):
    """The cache is missing, unreadable, or the input was not usable."""


@dataclass
class BuildReport:
    dealers: int
    zips: int
    dealers_without_location: int
    skipped_rows: int
    import_report: atflist.ImportReport | None = None


format_phone = atflist.format_phone


def build(
    db_path: str | Path,
    ffl_csv: str | Path,
    centroid_file: str | Path,
    *,
    source: str = "",
    list_code: str = "",
    min_rows: int = 1,
    now: dt.datetime | None = None,
    extra_meta: dict | None = None,
) -> BuildReport:
    """Build (or rebuild) the cache. Raises ``StoreError`` and leaves the old cache alone.

    ``ffl_csv`` may be any list format :mod:`ffl_lookup.atflist` reads (tab-separated
    ``.txt``, ``.csv``, ``.xlsx`` or a ``.zip`` of one of them).
    """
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
            except (ValueError, UnicodeDecodeError, zipfile.BadZipFile) as exc:
                raise StoreError(f"ZIP-centroid file: {exc}") from exc
            n_zips = con.execute("SELECT COUNT(*) FROM zips").fetchone()[0]
            if n_zips == 0:
                raise StoreError("The ZIP-centroid file had no usable rows.")

            try:
                report, rows = atflist.read(ffl_csv)
                added = _load_dealers(con, rows)
            except atflist.ListFormatError as exc:
                raise StoreError(str(exc)) from exc
            if added < min_rows:
                raise StoreError(
                    f"Only {added:,} dealers loaded (minimum {min_rows:,}). "
                    "Keeping the previous cache. Is this the right file?"
                )
            _index_words(con)
            con.executescript(INDEXES_AFTER_LOAD)
            con.execute(
                "UPDATE dealers SET lat = (SELECT lat FROM zips WHERE zips.zip = dealers.zip),"
                " lon = (SELECT lon FROM zips WHERE zips.zip = dealers.zip)"
            )
            nowstamp = (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
            missing = con.execute("SELECT COUNT(*) FROM dealers WHERE lat IS NULL").fetchone()[0]
            meta = {
                "schema": str(SCHEMA_VERSION),
                "built_at": nowstamp,
                "source": source or Path(str(ffl_csv)).name,
                "list_code": list_code or report.list_code,
                "dealer_count": str(added),
                "zip_count": str(n_zips),
                "sha256": report.sha256,
                "format": report.format,
                "without_location": str(missing),
                "import_report": json.dumps(report.to_dict()),
                **(extra_meta or {}),
            }
            con.executemany("INSERT INTO meta VALUES (?,?)", meta.items())
            con.commit()
        os.replace(tmp, db_path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return BuildReport(added, n_zips, missing, report.rows_skipped, report)


def _load_dealers(con: sqlite3.Connection, rows) -> int:
    added = 0
    batch = []
    for row in rows:
        batch.append(row)
        added += 1
        if len(batch) >= 5000:
            _insert(con, batch)
            batch = []
    if batch:
        _insert(con, batch)
    return added


def _insert(con: sqlite3.Connection, batch: list) -> None:
    con.executemany(
        "INSERT INTO dealers (license, license_type, expiry_code, name, business_name, street,"
        " city, state, zip, phone, mail_street, mail_city, mail_state, mail_zip)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        batch,
    )


def _index_words(con: sqlite3.Connection) -> None:
    vocab = set()
    batch = []
    for dealer_id, name, business, city in con.execute(
        "SELECT id, name, business_name, city FROM dealers"
    ).fetchall():
        for field_no, text in ((FIELD_NAME, name), (FIELD_BUSINESS, business), (FIELD_CITY, city)):
            for word in set(fuzzy.words(text)):
                batch.append((word, dealer_id, field_no))
                vocab.add(word)
        if len(batch) >= 20000:
            con.executemany("INSERT INTO words VALUES (?,?,?)", batch)
            batch = []
    if batch:
        con.executemany("INSERT INTO words VALUES (?,?,?)", batch)
    con.executemany(
        "INSERT INTO grams VALUES (?,?)",
        ((g, w) for w in vocab for g in fuzzy.trigrams(w)),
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
    text: str | None = None


class Store:
    """Read-only handle on the cache."""

    def __init__(self, db_path: str | Path):
        self.path = Path(db_path)
        if not self.path.exists():
            raise StoreError(
                f"No FFL data at {self.path}. Download the monthly list from the ATF Federal "
                "Firearms Listings page, then run `ffl-lookup import <file>`. "
                "To try it first with made-up data, run `ffl-lookup demo`."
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
                "The cache was built by a different version of ffl-lookup. Rebuild it from "
                "the saved list with `ffl-lookup reindex`, or import the list again with "
                "`ffl-lookup import <file>`."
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

        scores = None
        if q.text is not None:
            terms, zip_terms = split_text(q.text)
            if not terms and not zip_terms:
                raise ValueError(
                    "Type a name, city or ZIP to search for (words of 2 or more letters)."
                )
            for z in zip_terms:
                if len(z) == 5 and not zip5 and q.radius is None:
                    where.append("zip = ?")
                    args.append(z)
                elif len(z) == 3 and not zip5:
                    where.append("zip LIKE ?")
                    args.append(z + "%")
            if terms:
                scores = fuzzy.score_dealers(self.con, terms)
                if not scores:
                    return [], 0
            elif not where:
                raise ValueError("Type a name, city or ZIP to search for.")

        if not where and scores is None:
            raise ValueError(
                "Give at least one of: a name or city to search for, ZIP, radius, license "
                "number, or state."
            )

        # Only fixed clause strings are joined here; every value goes through ``args``.
        base = "SELECT * FROM dealers WHERE " + (" AND ".join(where) or "1")  # noqa: S608
        if scores is None:
            batches = [(base, args)]
        else:
            ids = list(scores)
            batches = []
            for i in range(0, len(ids), 900):
                chunk = ids[i : i + 900]
                batches.append((base + f" AND id IN ({','.join('?' * len(chunk))})", args + chunk))
        rows = []
        for sql, sql_args in batches:
            for r in self.con.execute(sql, sql_args):
                item = _row_to_dict(r)
                if center:
                    if r["lat"] is None:
                        continue
                    dist = geo.haversine_mi(center[0], center[1], r["lat"], r["lon"])
                    if dist > q.radius:
                        continue
                    item["distance_mi"] = round(dist, 1)
                if scores is not None:
                    matched, total_score = scores[r["id"]]
                    item["matched_words"] = matched
                    item["score"] = round(total_score / len(terms), 3)
                rows.append(item)

        if scores is not None:
            rows.sort(
                key=lambda d: (
                    -d["matched_words"],
                    -d["score"],
                    d["distance_mi"] if d["distance_mi"] is not None else 0,
                    d["business_name"] or d["name"] or "",
                    d["license"],
                )
            )
        elif center:
            rows.sort(key=lambda d: (d["distance_mi"], d["license"]))
        else:
            rows.sort(
                key=lambda d: (d["state"] or "", d["city"] or "", d["name"] or "", d["license"])
            )
        total = len(rows)
        return rows[: max(1, q.limit)], total


def split_text(text: str) -> tuple:
    """Split a free-text query into fuzzy words and ZIP terms (3 or 5 digits, or ZIP+4)."""
    terms, zips = [], []
    pieces = [p for p in re.split(r"[\s,;]+", text or "") if p]
    for raw in pieces:
        digits = re.sub(r"\D", "", raw)
        is_number = digits == re.sub(r"[\s\-]", "", raw)
        # 5 digits or ZIP+4 is a ZIP. 3 digits is a ZIP area only on its own: inside a
        # longer query it is more likely part of a name ("Store 123").
        if is_number and (len(digits) in (5, 9) or (len(digits) == 3 and len(pieces) == 1)):
            zips.append(digits[:5])
        else:
            terms.extend(fuzzy.words(raw))
    # Keep order, drop repeats.
    return list(dict.fromkeys(terms)), list(dict.fromkeys(zips))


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
