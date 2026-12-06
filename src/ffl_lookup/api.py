"""The importable core: fetch, cache and search, with no CLI or web code in it.

This module is the public API. The CLI, the web tool and anything else that
wraps the lookup (an MCP server, a script, a notebook) should go through
``FFLLookup``::

    from ffl_lookup import FFLLookup

    ffl = FFLLookup()                    # cache in ~/.cache/ffl-lookup
    ffl.update()                         # download ATF list + ZIP centroids, build the cache
    result = ffl.search(zip="66101", radius=25)
    result.to_dict()                     # JSON-safe

Inputs are plain strings and numbers. Anything a caller can fix raises
``LookupInputError`` with a message that is fine to show to a user. Results are
plain dataclasses with ``to_dict()``.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import atflist, fetch, licenses, store
from .config import default_data_dir
from .fetch import FetchError
from .licenses import LicenseError
from .store import StoreError

DISCLAIMER = (
    "Source: ATF Federal Firearms Listings (public). The list does not show SOT/NFA status, "
    "and distances are ZIP-centroid estimates. Confirm a license with the dealer before shipping."
)
STALE_AFTER_DAYS = 45
MAX_LIMIT = 500


class LookupInputError(ValueError):
    """The search input was invalid. The message is safe to show to the user."""


ADDRESS_NOTE = (
    "Addresses and phone numbers are hidden by default. Many licensees work from home, so a "
    "premise address is often a private residence."
)

# Fields every result carries. Nothing here locates a person's home.
PUBLIC_FIELDS = (
    "license",
    "license_type",
    "license_type_name",
    "business_name",
    "city",
    "state",
    "distance_mi",
)
# Only with ``include_addresses=True`` (local CLI ``--show-addresses``, or an explicit opt-in
# in a wrapper). The web tool never sets it.
ADDRESS_FIELDS = (
    "licensee_name",
    "street",
    "zip",
    "phone",
    "mail_street",
    "mail_city",
    "mail_state",
    "mail_zip",
    "lat",
    "lon",
)


@dataclass
class Dealer:
    """One licensee. Address fields are ``None`` unless addresses were requested."""

    license: str
    license_type: str
    license_type_name: str
    business_name: str
    city: str
    state: str
    distance_mi: float | None = None
    licensee_name: str | None = None
    street: str | None = None
    zip: str | None = None
    phone: str | None = None
    mail_street: str | None = None
    mail_city: str | None = None
    mail_state: str | None = None
    mail_zip: str | None = None
    lat: float | None = None
    lon: float | None = None
    addresses_included: bool = False
    score: float | None = None

    @classmethod
    def from_row(cls, row: dict, include_addresses: bool) -> Dealer:
        # ATF leaves BUSINESS_NAME blank for many licensees; the licensee name is the
        # name on the public license, so it stands in as the display name.
        display = row.get("business_name") or row.get("name") or ""
        d = cls(
            license=row["license"],
            license_type=row["license_type"],
            license_type_name=row["license_type_name"],
            business_name=display,
            city=row.get("city") or "",
            state=row.get("state") or "",
            distance_mi=row.get("distance_mi"),
            score=row.get("score"),
        )
        if include_addresses:
            d.licensee_name = row.get("name")
            for key in ADDRESS_FIELDS[1:]:
                setattr(d, key, row.get(key))
            d.addresses_included = True
        return d

    def to_dict(self) -> dict:
        keys = PUBLIC_FIELDS + (ADDRESS_FIELDS if self.addresses_included else ())
        out = {k: getattr(self, k) for k in keys}
        if self.score is not None:
            # Only on a name/city (fuzzy) search: 1.0 is an exact match on every word.
            out["score"] = self.score
        return out


@dataclass
class DataStatus:
    ready: bool
    path: str
    source: str = ""
    list_code: str = ""
    built_at: str = ""
    age_days: float | None = None
    stale: bool = False
    dealer_count: int = 0
    zip_count: int = 0
    list_month: str = ""
    format: str = ""
    sha256: str = ""
    without_location: int = 0
    message: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class SearchResult:
    query: dict
    count: int
    total: int
    truncated: bool
    dealers: list = field(default_factory=list)
    data: DataStatus | None = None
    notes: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "query": self.query,
            "count": self.count,
            "total": self.total,
            "truncated": self.truncated,
            "results": [d.to_dict() for d in self.dealers],
            "addresses_included": any(d.addresses_included for d in self.dealers),
            "data": self.data.to_dict() if self.data else None,
            "notes": self.notes,
            "disclaimer": DISCLAIMER,
        }


@dataclass
class UpdateReport:
    dealers: int
    zips: int
    dealers_without_location: int
    skipped_rows: int
    ffl_source: str
    zcta_source: str
    list_code: str = ""
    unchanged: bool = False
    warnings: list = field(default_factory=list)
    import_report: dict | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class FFLLookup:
    """Fetch, cache and search the ATF FFL list."""

    def __init__(self, data_dir: str | Path | None = None):
        self.data_dir = Path(data_dir) if data_dir else default_data_dir()
        self.db_path = self.data_dir / "ffl.sqlite"

    # ------------------------------------------------------------------ status

    def status(self) -> DataStatus:
        """Describe the cache. Never raises when it is missing; ``ready`` is False."""
        try:
            with store.Store(self.db_path) as st:
                age = st.age_days()
                return DataStatus(
                    ready=True,
                    path=str(self.db_path),
                    source=st.meta.get("source", ""),
                    list_code=st.meta.get("list_code", ""),
                    built_at=st.meta.get("built_at", ""),
                    age_days=round(age, 1) if age is not None else None,
                    stale=age is not None and age > STALE_AFTER_DAYS,
                    dealer_count=int(st.meta.get("dealer_count", 0)),
                    zip_count=int(st.meta.get("zip_count", 0)),
                    list_month=atflist.list_month(st.meta.get("list_code", "")),
                    format=st.meta.get("format", ""),
                    sha256=st.meta.get("sha256", ""),
                    without_location=int(st.meta.get("without_location", 0)),
                )
        except StoreError as exc:
            return DataStatus(ready=False, path=str(self.db_path), message=str(exc))

    def import_report(self) -> dict | None:
        """The validation report saved when the current cache was built, or ``None``."""
        try:
            with store.Store(self.db_path) as st:
                raw = st.meta.get("import_report")
        except StoreError:
            return None
        return json.loads(raw) if raw else None

    # ------------------------------------------------------------------ update

    def update(
        self,
        *,
        ffl_file: str | Path | None = None,
        zcta_file: str | Path | None = None,
        max_age_days: float | None = None,
        min_rows: int | None = None,
        log=lambda msg: None,
    ) -> UpdateReport | None:
        """Fetch what is not supplied, build the cache, and swap it in.

        Pass ``ffl_file`` / ``zcta_file`` to use local files instead of downloading.
        With ``max_age_days`` the call does nothing (returns ``None``) when the
        cache is newer than that. A failed fetch or a bad file raises
        ``FetchError`` / ``StoreError`` and leaves the existing cache untouched.
        """
        if max_age_days is not None:
            current = self.status()
            if current.ready and current.age_days is not None and current.age_days < max_age_days:
                log(f"Cache is {current.age_days} days old; not updating.")
                return None

        raw = self.data_dir / "raw"
        code = ""
        if ffl_file:
            ffl_path = Path(ffl_file).expanduser()
            if ffl_path.is_dir():
                raise StoreError(f"{ffl_path} is a folder. Pass the list file itself.")
            if not ffl_path.is_file():
                raise StoreError(f"No such file: {ffl_path}")
            _precheck(ffl_path)
            default_min = 1
        else:
            log("Fetching the ATF FFL list...")
            got = fetch.fetch_atf(raw, log=log)
            ffl_path, code = got.path, got.code
            default_min = 10_000
        if zcta_file:
            zcta_path = Path(zcta_file).expanduser()
            if not zcta_path.is_file():
                raise StoreError(f"No such file: {zcta_path}")
        else:
            zcta_path = self._cached_zcta(raw, log)

        return self._build(ffl_path, zcta_path, code, min_rows, default_min, log)

    def _build(self, ffl_path, zcta_path, code, min_rows, default_min, log) -> UpdateReport:
        raw = self.data_dir / "raw"
        log("Building the cache...")
        report = store.build(
            self.db_path,
            ffl_path,
            zcta_path,
            source=ffl_path.name,
            list_code=code or atflist.list_code_from_name(ffl_path.name),
            min_rows=min_rows if min_rows is not None else default_min,
            extra_meta={"source_copy": ffl_path.name},
        )
        # Only a list that built cleanly is kept for `reindex`.
        kept = _keep_copy(ffl_path, raw)
        _prune(raw, keep_name=kept.name if kept else None)
        imp = report.import_report
        return UpdateReport(
            report.dealers,
            report.zips,
            report.dealers_without_location,
            report.skipped_rows,
            ffl_path.name,
            zcta_path.name,
            list_code=imp.list_code if imp else "",
            warnings=list(imp.warnings) if imp else [],
            import_report=imp.to_dict() if imp else None,
        )

    def validate_list(self, path: str | Path) -> atflist.ImportReport:
        """Check a downloaded list file (format, columns, rows) without touching the cache.

        Raises ``StoreError`` with a plain-English reason when it cannot be the list.
        """
        try:
            return atflist.inspect(Path(path).expanduser())
        except atflist.ListFormatError as exc:
            raise StoreError(str(exc)) from exc

    def import_list(
        self,
        path: str | Path,
        *,
        zcta_file: str | Path | None = None,
        force: bool = False,
        min_rows: int | None = None,
        log=lambda msg: None,
    ) -> UpdateReport:
        """Import the monthly list you downloaded from atf.gov and build the local index.

        Accepts the tab-separated ``.txt`` ATF publishes, a ``.csv``, the ``.xlsx``,
        or a ``.zip`` of one of them. When the same file (by SHA-256) is already
        loaded, nothing is rebuilt and the report has ``unchanged=True``, unless
        ``force``. A bad file raises ``StoreError`` and keeps the current cache.
        """
        ffl_path = Path(path).expanduser()
        if ffl_path.is_dir():
            raise StoreError(f"{ffl_path} is a folder. Pass the list file itself.")
        if not ffl_path.is_file():
            raise StoreError(f"No such file: {ffl_path}")
        if not force:
            current = self.status()
            if current.ready and current.sha256:
                digest = _sha256(ffl_path)
                if digest == current.sha256:
                    return UpdateReport(
                        current.dealer_count,
                        current.zip_count,
                        current.without_location,
                        0,
                        ffl_path.name,
                        "",
                        list_code=current.list_code,
                        unchanged=True,
                        import_report=self.import_report(),
                    )
        _precheck(ffl_path)
        if zcta_file:
            zcta_path = Path(zcta_file).expanduser()
            if not zcta_path.is_file():
                raise StoreError(f"No such file: {zcta_path}")
        else:
            zcta_path = self._cached_zcta(self.data_dir / "raw", log)
        return self._build(ffl_path, zcta_path, "", min_rows, 1, log)

    def reindex(self, *, zcta_file: str | Path | None = None, log=lambda msg: None):
        """Rebuild the cache from the last imported list kept in ``<data dir>/raw``.

        Use it after upgrading ffl-lookup when the cache format changed.
        """
        raw = self.data_dir / "raw"
        source = _last_list(raw, _meta_value(self.db_path, "source_copy"))
        if not source:
            raise StoreError(
                "There is no saved list to rebuild from. Import the list again: "
                "ffl-lookup import <path to the file you downloaded from atf.gov>"
            )
        return self.import_list(source, zcta_file=zcta_file, force=True, log=log)

    def check_license(self, number: str) -> dict:
        """Validate one FFL number and look it up in the loaded list.

        Returns ``{"check": {...}, "found": bool | None, "listing": {...} | None,
        "matches": [...]}``. ``found`` is ``None`` when no list is loaded. The listing
        carries public fields only (no addresses).
        """
        check = licenses.validate(number)
        out = {"check": check.to_dict(), "found": None, "listing": None, "matches": []}
        if not check.valid:
            return out
        try:
            result = self.search(license=check.normalized, limit=5)
        except StoreError:
            out["note"] = "No FFL list is loaded, so the number was checked for format only."
            return out
        out["found"] = bool(result.dealers)
        out["listing"] = result.dealers[0].to_dict() if result.dealers else None
        if not result.dealers:
            # Same licensee, different expiration code: the list renews the code.
            near = self.search(
                license="-".join(check.normalized.split("-")[:4])
                + "-XX-"
                + check.parts["sequence"],
                limit=5,
            )
            out["matches"] = [d.to_dict() for d in near.dealers]
            out["note"] = "Not in the loaded list. " + (
                "The same license with a different expiration code is listed below; "
                "the dealer may have renewed."
                if near.dealers
                else "Check the number with the dealer, or load a newer list."
            )
        out["data"] = result.data.to_dict() if result.data else None
        return out

    def _cached_zcta(self, raw: Path, log) -> Path:
        """Reuse a downloaded Gazetteer for up to a year, since it changes rarely."""
        cached = sorted(raw.glob("*_Gaz_zcta_national.zip")) if raw.is_dir() else []
        if cached:
            age = dt.datetime.now().timestamp() - cached[-1].stat().st_mtime
            if age < 365 * 86400:
                return cached[-1]
        log("Fetching ZIP centroids (U.S. Census ZCTA Gazetteer)...")
        return fetch.fetch_centroids(raw, log=log).path

    # ------------------------------------------------------------------ search

    def search(
        self,
        *,
        zip: str | None = None,  # noqa: A002 - keyword name matches the CLI and JSON
        radius: float | None = None,
        license: str | None = None,  # noqa: A002
        contains: bool = False,
        name: str | None = None,
        state: str | None = None,
        types: list | tuple | None = None,
        transfer_capable: bool = False,
        limit: int = 25,
        include_addresses: bool = False,
        query: str | None = None,
    ) -> SearchResult:
        """Search by ZIP, radius from a ZIP, license number (full or partial), name or state.

        ``radius`` is in miles and needs ``zip``. ``license`` accepts the full
        ``R-DD-CCC-TT-EE-SSSSS`` form, leading parts (``1-57``), ``X``/``*``
        wildcards, or a 5-digit sequence number; ``contains=True`` matches any
        substring instead. ``transfer_capable`` keeps only license types that
        can receive a shipped transfer.

        Results carry only business name, city, state, license type and number
        (plus distance) unless ``include_addresses=True``. Leave it off for
        anything hosted or shared: many licensees are home-based.

        ``query`` is free text, the way a person types it: business or licensee name
        words, a city, a ZIP, or a license number. A license number is searched as one;
        anything else is a typo-tolerant name and city search, best match first, with
        a ``score`` on each result. It combines with every other filter.
        """
        if query is not None:
            query = str(query).strip()
            if not query:
                raise LookupInputError("Type a name, city, ZIP or license number to search for.")
            if len(query) > 200:
                raise LookupInputError("That search is too long (200 characters at most).")
            if not license and looks_like_license(query):
                license, query = query, None
        try:
            limit = int(limit)
        except (TypeError, ValueError) as exc:
            raise LookupInputError("limit must be a number.") from exc
        limit = max(1, min(limit, MAX_LIMIT))
        if radius is not None:
            try:
                radius = float(radius)
            except (TypeError, ValueError) as exc:
                raise LookupInputError("radius must be a number of miles.") from exc

        type_list = tuple(str(t).strip() for t in (types or ()) if str(t).strip())
        if transfer_capable:
            type_list = tuple(t for t in type_list if t.zfill(2) in licenses.TRANSFER_TYPES) or (
                licenses.TRANSFER_TYPES
            )

        q = store.Query(
            zip=zip or None,
            radius=radius,
            license=license or None,
            contains=contains,
            name=name or None,
            state=state or None,
            types=type_list,
            limit=limit,
            text=query,
        )
        with store.Store(self.db_path) as st:
            try:
                rows, total = st.search(q)
            except (ValueError, LicenseError) as exc:
                raise LookupInputError(str(exc)) from exc
            age = st.age_days()
            data = self.status()
        dealers = [Dealer.from_row(r, include_addresses) for r in rows]
        notes = []
        if age is not None and age > STALE_AFTER_DAYS:
            notes.append(f"The cache is {int(age)} days old. Run `ffl-lookup update`.")
        if radius is not None:
            notes.append("Distances are ZIP-centroid estimates.")
        if query is not None and dealers:
            notes.append("Name and city matches allow small typos; best matches first.")
        if not include_addresses:
            notes.append(ADDRESS_NOTE)
        echo = {
            k: v
            for k, v in {
                "zip": zip,
                "radius_mi": radius,
                "query": query,
                "license": license,
                "contains": contains or None,
                "name": name,
                "state": state,
                "types": list(type_list) or None,
                "limit": limit,
            }.items()
            if v not in (None, "")
        }
        return SearchResult(echo, len(dealers), total, total > len(dealers), dealers, data, notes)


_LICENSE_LIKE = re.compile(
    r"^\s*(?:(?:FFL|LIC(?:ENSE)?)\b|#)"
    r"|^\s*\d\s*[-\u2010-\u2015\u2212 ]\s*\d\d\s*[-\u2010-\u2015\u2212 ]"
    r"|^\s*\d{8}[0-9][0-9A-Za-z]\d{5}\s*$",
    re.IGNORECASE,
)


def looks_like_license(text: str) -> bool:
    """True for text that is clearly meant as a license number, not a name, city or ZIP."""
    return bool(_LICENSE_LIKE.search(text or ""))


def _code_from_name(filename: str) -> str:
    return atflist.list_code_from_name(filename)


def _precheck(path: Path) -> None:
    """Fail fast on a file that cannot be the list, before downloading anything else."""
    try:
        atflist.read(path)
    except atflist.ListFormatError as exc:
        raise StoreError(str(exc)) from exc


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _keep_copy(src: Path, raw: Path) -> Path | None:
    """Keep a copy of the imported list so ``reindex`` can rebuild without the original."""
    raw.mkdir(parents=True, exist_ok=True)
    dest = raw / src.name
    try:
        if dest.exists() and dest.samefile(src):
            return dest
        tmp = dest.with_name(dest.name + ".part")
        shutil.copyfile(src, tmp)
        os.replace(tmp, dest)
        return dest
    except OSError:
        return None


def _is_list_file(p: Path) -> bool:
    name = p.name.lower()
    return (
        p.is_file()
        and "_gaz_" not in name
        and not name.endswith(".part")
        and name.endswith((".csv", ".txt", ".xlsx", ".zip"))
    )


def _last_list(raw: Path, preferred: str | None) -> Path | None:
    if not raw.is_dir():
        return None
    if preferred and (raw / preferred).is_file():
        return raw / preferred
    files = sorted((p for p in raw.iterdir() if _is_list_file(p)), key=lambda p: p.stat().st_mtime)
    return files[-1] if files else None


def _meta_value(db_path: Path, key: str) -> str | None:
    """Read one meta value from any cache version (used to find the list to rebuild from)."""
    if not db_path.exists():
        return None
    try:
        with closing(sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)) as con:
            row = con.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    except sqlite3.Error:
        return None
    return row[0] if row else None


def _prune(raw: Path, keep: int = 2, keep_name: str | None = None) -> None:
    """Keep the newest few lists so the cache dir does not grow forever."""
    if not raw.is_dir():
        return
    files = sorted(
        (p for p in raw.iterdir() if _is_list_file(p)),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old in files[keep:]:
        if old.name != keep_name:
            old.unlink(missing_ok=True)


__all__ = [
    "ADDRESS_FIELDS",
    "looks_like_license",
    "PUBLIC_FIELDS",
    "Dealer",
    "DataStatus",
    "FFLLookup",
    "FetchError",
    "LicenseError",
    "LookupInputError",
    "SearchResult",
    "StoreError",
    "UpdateReport",
]
