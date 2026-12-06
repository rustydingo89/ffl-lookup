import csv
import io
import json

import pytest

from ffl_lookup import cli


@pytest.fixture
def cache(tmp_path, fixtures):
    d = str(tmp_path / "c")
    rc = cli.run(
        [
            "--data-dir",
            d,
            "update",
            "--ffl-file",
            str(fixtures / "mini-ffl-list.csv"),
            "--zcta-file",
            str(fixtures / "mini-zcta.txt"),
        ],
        out=io.StringIO(),
    )
    assert rc == 0
    return d


def run(cache, *args):
    out = io.StringIO()
    rc = cli.run(["--data-dir", cache, *args], out=out)
    return rc, out.getvalue()


def test_search_table(cache):
    rc, text = run(cache, "search", "--zip", "00101", "--radius", "10")
    assert rc == 0
    assert "Alpha Fake Arms (DEMO)" in text
    assert "mi" in text and "ZIP-centroid estimates" in text


def test_search_json_is_clean(cache):
    rc, text = run(cache, "search", "--license", "9-02", "--json")
    data = json.loads(text)  # stdout is only JSON
    assert rc == 0 and data["count"] == 3
    assert set(data["results"][0]) == {
        "license",
        "license_type",
        "license_type_name",
        "business_name",
        "city",
        "state",
        "distance_mi",
    }
    assert data["addresses_included"] is False


def test_search_csv(cache):
    rc, text = run(cache, "search", "--state", "ZZ", "--csv")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert rc == 0 and len(rows) == 4 and rows[0]["license"].startswith("9-")


def test_no_matches_exit_code_1(cache):
    rc, text = run(cache, "search", "--license", "9-09")
    assert rc == 1 and "No matches" in text


def test_input_error_exit_code_2(cache, capsys):
    rc, _ = run(cache, "search", "--zip", "12")
    assert rc == 2
    assert "error:" in capsys.readouterr().err


def test_missing_cache_message(tmp_path, capsys):
    rc = cli.run(
        ["--data-dir", str(tmp_path / "none"), "search", "--zip", "00101"], out=io.StringIO()
    )
    assert rc == 2
    assert "ffl-lookup update" in capsys.readouterr().err


def test_status_text_and_json(cache, tmp_path):
    rc, text = run(cache, "status")
    assert rc == 0 and "Dealers:  8" in text
    rc, text = run(cache, "status", "--json")
    assert json.loads(text)["ready"] is True
    rc, text = (
        cli.run(["--data-dir", str(tmp_path / "none"), "status"], out=(o := io.StringIO())),
        o.getvalue(),
    )
    assert rc == 1 and "No data yet" in text


def test_update_max_age_is_a_noop(cache, fixtures):
    rc, text = run(
        cache,
        "update",
        "--max-age",
        "30",
        "--json",
        "--ffl-file",
        str(fixtures / "mini-ffl-list.csv"),
    )
    assert rc == 0 and json.loads(text) == {"updated": False}


def test_update_json(tmp_path, fixtures):
    out = io.StringIO()
    rc = cli.run(
        [
            "--data-dir",
            str(tmp_path),
            "update",
            "--json",
            "--ffl-file",
            str(fixtures / "mini-ffl-list.csv"),
            "--zcta-file",
            str(fixtures / "mini-zcta.txt"),
        ],
        out=out,
    )
    assert rc == 0 and json.loads(out.getvalue())["dealers"] == 8


def test_update_bad_file_reports_error(tmp_path, capsys):
    bad = tmp_path / "bad.csv"
    bad.write_text("x\n1\n")
    rc = cli.run(["--data-dir", str(tmp_path), "update", "--ffl-file", str(bad)], out=io.StringIO())
    assert rc == 2 and "error:" in capsys.readouterr().err


def test_transfer_capable_and_type_flags(cache):
    rc, text = run(cache, "search", "--state", "ZZ", "--transfer-capable", "--json")
    assert json.loads(text)["count"] == 3
    rc, text = run(cache, "search", "--state", "ZZ", "--type", "03", "--json")
    assert json.loads(text)["count"] == 1


def test_argparse_requires_a_command():
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args([])


def test_json_and_csv_are_mutually_exclusive(cache):
    with pytest.raises(SystemExit):
        run(cache, "search", "--zip", "00101", "--json", "--csv")


def test_addresses_hidden_by_default(cache):
    rc, text = run(cache, "search", "--zip", "00101")
    assert "1 Test St" not in text and "555" not in text
    assert "--show-addresses" in text
    rc, text = run(cache, "search", "--zip", "00101", "--csv")
    assert "street" not in text.splitlines()[0] and "phone" not in text.splitlines()[0]


def test_show_addresses_opt_in(cache):
    rc, text = run(cache, "search", "--zip", "00101", "--show-addresses")
    assert "1 Test St" in text and "(555) 010-0001" in text
    rc, text = run(cache, "search", "--license", "00001", "--show-addresses", "--json")
    d = json.loads(text)["results"][0]
    assert d["street"] == "1 Test St" and d["mail_street"] == "1 Test St"
    assert d["licensee_name"] == "ALPHA FAKE LLC" and d["zip"] == "00101"
    rc, text = run(cache, "search", "--zip", "00101", "--csv", "--show-addresses")
    assert "mail_street" in text.splitlines()[0]


def test_update_has_no_browser_option():
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["update", "--browser", "always"])
