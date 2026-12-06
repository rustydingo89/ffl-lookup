"""Download the current ATF FFL list and the Census ZIP centroids at run time.

Nothing here is bundled with the package; every call goes to the public source.

ATF publishes one CSV per month at a predictable address
(``.../ffl/MMYY-ffl-list.csv``). Their CDN often answers plain scripted requests
with HTTP 403, so the fetcher tries, in order:

1. a plain HTTPS request with ordinary browser headers;
2. optionally, a real Chrome window driven by Playwright (``pip install
   "ffl-lookup[browser]"``, run under ``xvfb-run`` on a server);
3. otherwise it stops with a clear message telling you to download the file in
   a browser and pass it with ``--ffl-file``.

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
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0 Safari/537.36 ffl-lookup/0.1"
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


def _browser_get(url: str) -> tuple:
    """Fetch through a real Chrome window. Returns (status, bytes)."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise FetchError("playwright is not installed") from exc
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel="chrome",
            headless=False,
            args=["--disable-blink-features=AutomationControlled"],
        )
        try:
            page = browser.new_context().new_page()
            resp = page.goto(ATF_PAGE, wait_until="domcontentloaded", timeout=90_000)
            if not resp or resp.status != 200:
                raise FetchError(f"ATF listings page returned HTTP {resp.status if resp else '?'}")
            status, text = page.evaluate(
                "async u => { const r = await fetch(u); "
                "return [r.status, r.ok ? await r.text() : '']; }",
                url,
            )
            return status, text.encode("utf-8")
        finally:
            browser.close()


def fetch_atf(
    dest_dir: str | Path,
    *,
    today: dt.date | None = None,
    url_template: str | None = None,
    min_bytes: int | None = None,
    use_browser: str = "auto",
    log=lambda msg: None,
) -> Downloaded:
    """Download the newest ATF FFL CSV into ``dest_dir`` and return where it landed.

    ``use_browser``: ``"auto"`` (only after a plain request is refused), ``"always"``
    or ``"never"``.
    """
    dest_dir = Path(dest_dir)
    url_template = url_template or ATF_FILE_URL
    min_bytes = ATF_MIN_BYTES if min_bytes is None else min_bytes
    refused = False
    for code in month_codes(today):
        url = url_template.format(code=code)
        data, status = b"", 0
        if use_browser != "always":
            status, data = _http_get(url)
            log(f"{code}: HTTP {status}")
            if status in (401, 403):
                refused = True
        if use_browser == "always" or (status in (401, 403) and use_browser == "auto"):
            try:
                status, data = _browser_get(url)
                log(f"{code} (browser): HTTP {status}")
            except FetchError as exc:
                log(f"browser fetch unavailable: {exc}")
        if status == 200 and looks_like_ffl_csv(data, min_bytes):
            path = dest_dir / f"{code}-ffl-list.csv"
            _write_atomic(path, data)
            return Downloaded(path, url, code)
        if status == 200:
            log(f"{code}: downloaded but it did not look like the FFL list; ignoring")
    hint = ""
    if refused:
        hint = (
            " ATF's site refused scripted requests. Download the newest list in a browser from "
            f"{ATF_PAGE} and run `ffl-lookup update --ffl-file <that file>`, or install the "
            'browser extra (pip install "ffl-lookup[browser]") and run under xvfb-run.'
        )
    raise FetchError("Could not fetch a valid ATF FFL list." + hint)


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
