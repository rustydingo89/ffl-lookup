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
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import fetch, licenses, store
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
        )
        if include_addresses:
            d.licensee_name = row.get("name")
            for key in ADDRESS_FIELDS[1:]:
                setattr(d, key, row.get(key))
            d.addresses_included = True
        return d

    def to_dict(self) -> dict:
        keys = PUBLIC_FIELDS + (ADDRESS_FIELDS if self.addresses_included else ())
        return {k: getattr(self, k) for k in keys}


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
                )
        except StoreError:
            return DataStatus(ready=False, path=str(self.db_path))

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
            ffl_path = Path(ffl_file)
            if not ffl_path.is_file():
                raise StoreError(f"No such file: {ffl_path}")
            default_min = 1
        else:
            log("Fetching the ATF FFL list...")
            got = fetch.fetch_atf(raw, log=log)
            ffl_path, code = got.path, got.code
            default_min = 10_000
        if zcta_file:
            zcta_path = Path(zcta_file)
            if not zcta_path.is_file():
                raise StoreError(f"No such file: {zcta_path}")
        else:
            zcta_path = self._cached_zcta(raw, log)

        log("Building the cache...")
        report = store.build(
            self.db_path,
            ffl_path,
            zcta_path,
            source=ffl_path.name,
            list_code=code or _code_from_name(ffl_path.name),
            min_rows=min_rows if min_rows is not None else default_min,
        )
        _prune(raw)
        return UpdateReport(
            report.dealers,
            report.zips,
            report.dealers_without_location,
            report.skipped_rows,
            ffl_path.name,
            zcta_path.name,
        )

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
        """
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
        if not include_addresses:
            notes.append(ADDRESS_NOTE)
        echo = {
            k: v
            for k, v in {
                "zip": zip,
                "radius_mi": radius,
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


def _code_from_name(filename: str) -> str:
    stem = filename.split("-")[0]
    return stem if stem.isdigit() and len(stem) == 4 else ""


def _prune(raw: Path, keep: int = 2) -> None:
    """Keep the newest few downloaded lists so the cache dir does not grow forever."""
    if not raw.is_dir():
        return
    files = sorted(
        raw.glob("[0-9][0-9][0-9][0-9]-ffl-list.csv"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    for old in files[keep:]:
        old.unlink(missing_ok=True)


__all__ = [
    "ADDRESS_FIELDS",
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
