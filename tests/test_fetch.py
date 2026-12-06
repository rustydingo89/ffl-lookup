"""Fetch tests run against a throw-away local HTTP server. Nothing touches atf.gov."""

import datetime as dt
import io
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from ffl_lookup import FetchError, FFLLookup, fetch

FAKE_CSV = (
    b"LIC_REGN,LIC_DIST,LIC_CNTY,LIC_TYPE,LIC_XPRDTE,LIC_SEQN,LICENSE_NAME,BUSINESS_NAME,"
    b"PREMISE_STREET,PREMISE_CITY,PREMISE_STATE,PREMISE_ZIP_CODE,VOICE_PHONE\n"
    b"9,01,001,01,1A,00001,FAKE LLC,Fake (DEMO),1 Test St,Aville,YY,00101,5550100001\n"
)


def fake_zip(fixtures):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("2026_Gaz_zcta_national.txt", (fixtures / "mini-zcta.txt").read_text())
    return buf.getvalue()


@pytest.fixture
def server():
    routes = {}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            hit = routes.get(self.path)
            if hit is None:
                self.send_response(404)
                self.end_headers()
                return
            code, body = hit
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield routes, f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()
    srv.server_close()


def test_month_codes_wrap_the_year():
    assert fetch.month_codes(dt.date(2027, 1, 15)) == ["0127", "1226", "1126"]
    assert fetch.month_codes(dt.date(2026, 12, 6), count=1) == ["1226"]


def test_fetch_atf_falls_back_to_earlier_months(server, tmp_path):
    routes, base = server
    routes["/ffl/1126-ffl-list.csv"] = (200, FAKE_CSV)  # only last month exists
    got = fetch.fetch_atf(
        tmp_path,
        today=dt.date(2026, 12, 6),
        url_template=base + "/ffl/{code}-ffl-list.csv",
        min_bytes=10,
        use_browser="never",
    )
    assert got.code == "1126" and got.path.name == "1126-ffl-list.csv"
    assert got.path.read_bytes() == FAKE_CSV
    assert not list(tmp_path.glob("*.part"))


def test_fetch_atf_rejects_html_and_tiny_files(server, tmp_path):
    routes, base = server
    routes["/ffl/1226-ffl-list.csv"] = (200, b"<html>Access denied page</html>" * 5)
    routes["/ffl/1126-ffl-list.csv"] = (200, FAKE_CSV)
    with pytest.raises(FetchError):
        fetch.fetch_atf(
            tmp_path,
            today=dt.date(2026, 12, 6),
            url_template=base + "/ffl/{code}-ffl-list.csv",
            min_bytes=10_000,
            use_browser="never",
        )
    assert not list(tmp_path.glob("*.csv"))


def test_fetch_atf_403_gives_a_helpful_message(server, tmp_path):
    routes, base = server
    for code in ("1226", "1126", "1026"):
        routes[f"/ffl/{code}-ffl-list.csv"] = (403, b"denied")
    with pytest.raises(FetchError, match="--ffl-file"):
        fetch.fetch_atf(
            tmp_path,
            today=dt.date(2026, 12, 6),
            url_template=base + "/ffl/{code}-ffl-list.csv",
            use_browser="never",
        )


def test_fetch_atf_browser_fallback(server, tmp_path, monkeypatch):
    routes, base = server
    routes["/ffl/1226-ffl-list.csv"] = (403, b"denied")
    monkeypatch.setattr(fetch, "_browser_get", lambda url: (200, FAKE_CSV))
    got = fetch.fetch_atf(
        tmp_path,
        today=dt.date(2026, 12, 6),
        url_template=base + "/ffl/{code}-ffl-list.csv",
        min_bytes=10,
    )
    assert got.code == "1226"


def test_fetch_atf_browser_unavailable_is_not_fatal(server, tmp_path, monkeypatch):
    routes, base = server
    routes["/ffl/1226-ffl-list.csv"] = (403, b"denied")

    def boom(url):
        raise FetchError("playwright is not installed")

    monkeypatch.setattr(fetch, "_browser_get", boom)
    logs = []
    with pytest.raises(FetchError):
        fetch.fetch_atf(
            tmp_path,
            today=dt.date(2026, 12, 6),
            url_template=base + "/ffl/{code}-ffl-list.csv",
            log=logs.append,
        )
    assert any("browser fetch unavailable" in m for m in logs)


def test_network_error_is_a_fetch_error(tmp_path):
    with pytest.raises(FetchError, match="Network error"):
        fetch.fetch_atf(
            tmp_path,
            today=dt.date(2026, 12, 6),
            url_template="http://127.0.0.1:9/{code}.csv",
            use_browser="never",
        )


def test_fetch_centroids_tries_older_years(server, tmp_path, fixtures):
    routes, base = server
    routes["/2025/gaz.zip"] = (200, fake_zip(fixtures))
    got = fetch.fetch_centroids(
        tmp_path, this_year=2026, url_template=base + "/{year}/gaz.zip", min_bytes=10
    )
    assert got.code == "2025" and got.path.exists()


def test_fetch_centroids_failure(server, tmp_path):
    _, base = server
    with pytest.raises(FetchError):
        fetch.fetch_centroids(tmp_path, this_year=2026, url_template=base + "/{year}/gaz.zip")


def test_update_downloads_both_and_builds(server, tmp_path, fixtures, monkeypatch):
    routes, base = server
    routes["/atf/1226-ffl-list.csv"] = (200, FAKE_CSV)
    routes["/census/2026/gaz.zip"] = (200, fake_zip(fixtures))
    monkeypatch.setattr(fetch, "ATF_FILE_URL", base + "/atf/{code}-ffl-list.csv")
    monkeypatch.setattr(fetch, "CENSUS_URL", base + "/census/{year}/gaz.zip")
    monkeypatch.setattr(fetch, "ATF_MIN_BYTES", 10)
    monkeypatch.setattr(fetch, "CENSUS_MIN_BYTES", 10)

    class FakeDate(dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 6)

    monkeypatch.setattr(fetch.dt, "date", FakeDate)
    ffl = FFLLookup(tmp_path)
    # The real default minimum (10,000 dealers) protects a live update from a truncated list.
    with pytest.raises(Exception, match="minimum"):
        ffl.update(use_browser="never")
    report = ffl.update(use_browser="never", min_rows=1)
    assert report.dealers == 1
    assert ffl.search(zip="00101", radius=5).total == 1
    assert ffl.status().list_code == "1226"
    # A second update reuses the downloaded Gazetteer.
    routes.pop("/census/2026/gaz.zip")
    assert ffl.update(use_browser="never", min_rows=1).dealers == 1
