"""Download the ATF FFL list and the Census ZIP centroids at run time.

Nothing here is bundled with the package.

**The ATF list: download it yourself (the primary path).** ATF publishes the
complete list of FFLs once a month on its Federal Firearms Listings page. Save
the newest ``MMYY-ffl-list.csv`` from that page in your browser and pass it to
``ffl-lookup update --ffl-file``. ``fetch_atf`` also makes one plain, direct
download attempt per recent month. ATF's site often declines scripted
requests; when it does, ``fetch_atf`` stops and says to use the manual path.
It does not retry with other tools.

**ZIP centroids** come from the U.S. Census Bureau ZCTA Gazetteer, which
allows direct downloads.

Every download is validated (size and header) and written atomically, so a bad
download never replaces a good file.
"""

from __future__ import annotations

import datetime as dt
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ATF_PAGE = (
    "https://www.atf.gov/firearms/tools-and-services-firearms-industry/federal-firearms-listings"
)
ATF_FILE_URL = "https://www.atf.gov/sites/default/files/ffl/{code}-ffl-list.csv"
CENSUS_URL = (
    "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/{year}_Gazetteer/"
    "{year}_Gaz_zcta_national.zip"
)
ATF_MIN_BYTES = 5_000_000
CENSUS_MIN_BYTES = 100_000
USER_AGENT = "ffl-lookup/0.1 (+https://github.com/rustydingo89/ffl-lookup)"
MANUAL_HINT = (
    "Download the newest list in your browser from the ATF Federal Firearms Listings page "
    f"({ATF_PAGE}), then run: ffl-lookup update --ffl-file <path to MMYY-ffl-list.csv>"
)


class FetchError(RuntimeError):
    """A download failed or the file did not look right."""


@dataclass
class Downloaded:
    path: Path
    url: str
    code: str


def month_codes(today: dt.date | None = None, count: int = 3) -> list:
    """``MMYY`` codes for this month and the ``count - 1`` before it."""
    day = (today or dt.date.today()).replace(day=1)
    codes = []
    for _ in range(count):
        codes.append(f"{day:%m%y}")
        day = (day - dt.timedelta(days=1)).replace(day=1)
    return codes


def _http_get(url: str, timeout: int = 120) -> tuple:
    req = urllib.request.Request(  # noqa: S310 - https URLs only, built from constants
        url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, b""
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise FetchError(f"Network error for {url}: {exc}") from exc


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def looks_like_ffl_csv(data: bytes, min_bytes: int) -> bool:
    return len(data) >= min_bytes and data.lstrip(b"\xef\xbb\xbf").startswith(b"LIC_REGN")


def fetch_atf(
    dest_dir: str | Path,
    *,
    today: dt.date | None = None,
    url_template: str | None = None,
    min_bytes: int | None = None,
    log=lambda msg: None,
) -> Downloaded:
    """Try a direct download of the newest ATF FFL CSV into ``dest_dir``.

    Tries this month and the two before. If ATF declines the request (401/403)
    or nothing valid is found, raises ``FetchError`` whose message explains the
    manual ``--ffl-file`` path.
    """
    dest_dir = Path(dest_dir)
    url_template = url_template or ATF_FILE_URL
    min_bytes = ATF_MIN_BYTES if min_bytes is None else min_bytes
    for code in month_codes(today):
        url = url_template.format(code=code)
        status, data = _http_get(url)
        log(f"{code}: HTTP {status}")
        if status in (401, 403):
            raise FetchError("ATF's site declined the direct download. " + MANUAL_HINT)
        if status == 200 and looks_like_ffl_csv(data, min_bytes):
            path = dest_dir / f"{code}-ffl-list.csv"
            _write_atomic(path, data)
            return Downloaded(path, url, code)
        if status == 200:
            log(f"{code}: downloaded but it did not look like the FFL list; ignoring")
    raise FetchError("Could not download a valid ATF FFL list. " + MANUAL_HINT)


def fetch_centroids(
    dest_dir: str | Path,
    *,
    this_year: int | None = None,
    url_template: str | None = None,
    min_bytes: int | None = None,
    log=lambda msg: None,
) -> Downloaded:
    """Download the newest Census ZCTA Gazetteer (zip) that exists, trying recent years."""
    year = this_year or dt.date.today().year
    url_template = url_template or CENSUS_URL
    min_bytes = CENSUS_MIN_BYTES if min_bytes is None else min_bytes
    last_error = ""
    for y in range(year, year - 5, -1):
        url = url_template.format(year=y)
        try:
            status, data = _http_get(url)
        except FetchError as exc:
            last_error = str(exc)
            continue
        log(f"{y}: HTTP {status}")
        if status == 200 and len(data) >= min_bytes and data[:2] == b"PK":
            path = Path(dest_dir) / f"{y}_Gaz_zcta_national.zip"
            _write_atomic(path, data)
            return Downloaded(path, url, str(y))
    raise FetchError(
        "Could not fetch the Census ZCTA Gazetteer." + (f" {last_error}" if last_error else "")
    )
