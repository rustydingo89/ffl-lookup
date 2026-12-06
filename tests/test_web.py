import json
import threading
import urllib.error
import urllib.request

import pytest

from ffl_lookup.web.server import create_server


@pytest.fixture
def base(ffl):
    srv = create_server(ffl, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def get(url):
    try:
        with urllib.request.urlopen(url) as r:  # noqa: S310
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def test_index_page_and_headers(base):
    status, headers, body = get(base + "/")
    assert status == 200 and b"FFL lookup" in body
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert "default-src 'none'" in headers["Content-Security-Policy"]
    assert "Access-Control-Allow-Origin" not in headers


def test_api_search_radius(base):
    status, _, body = get(base + "/api/search?zip=00101&radius=10&limit=5")
    data = json.loads(body)
    assert status == 200 and data["count"] >= 2
    assert data["results"][0]["distance_mi"] is not None


def test_api_search_license(base):
    _, _, body = get(base + "/api/search?license=9-02-010")
    assert json.loads(body)["total"] == 1


def test_api_filters(base):
    _, _, body = get(base + "/api/search?state=ZZ&transfer=1&type=01")
    assert json.loads(body)["total"] == 2


def test_api_bad_input_is_400(base):
    status, _, body = get(base + "/api/search?zip=1")
    assert status == 400 and "error" in json.loads(body)
    status, _, _ = get(base + "/api/search")
    assert status == 400
    status, _, _ = get(base + "/api/search?zip=00101&radius=abc")
    assert status == 400


def test_api_status_and_health(base):
    assert json.loads(get(base + "/api/status")[2])["ready"] is True
    assert get(base + "/healthz")[2] == b"ok"


def test_unknown_path_404_and_read_only(base):
    assert get(base + "/nope")[0] == 404
    assert get(base + "/../../etc/passwd")[0] == 404
    req = urllib.request.Request(base + "/api/search", data=b"x", method="POST")
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(req)  # noqa: S310
    assert exc.value.code == 405


def test_missing_cache_is_503(tmp_path):
    from ffl_lookup import FFLLookup

    srv = create_server(FFLLookup(tmp_path / "none"), "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        status, _, body = get(f"http://127.0.0.1:{srv.server_address[1]}/api/search?zip=00101")
        assert status == 503 and "ffl-lookup update" in json.loads(body)["error"]
        assert get(f"http://127.0.0.1:{srv.server_address[1]}/api/status")[0] == 200
    finally:
        srv.shutdown()
        srv.server_close()


def test_page_never_uses_innerhtml():
    # Results are built with textContent, so dealer data cannot inject markup.
    from ffl_lookup.web.server import PAGE

    assert "innerHTML" not in PAGE.read_text()


def test_web_never_returns_addresses(base):
    for q in [
        "zip=00101",
        "zip=00101&radius=10",
        "license=9-01",
        "zip=00101&show_addresses=1",
        "zip=00101&include_addresses=true",
    ]:
        _, _, body = get(base + "/api/search?" + q)
        text = body.decode()
        assert "Test St" not in text and "555" not in text, q
        data = json.loads(body)
        assert data["addresses_included"] is False
        for r in data["results"]:
            assert "street" not in r and "phone" not in r and "zip" not in r


def test_page_has_no_address_columns():
    from ffl_lookup.web.server import PAGE

    html = PAGE.read_text()
    assert "d.street" not in html and "d.phone" not in html


def test_web_does_not_reveal_the_cache_path(base):
    assert "path" not in json.loads(get(base + "/api/status")[2])
    assert "path" not in json.loads(get(base + "/api/search?zip=00101")[2])["data"]
