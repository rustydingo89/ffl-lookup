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
    err = capsys.readouterr().err
    assert "ffl-lookup import" in err and "ffl-lookup demo" in err


def test_status_text_and_json(cache, tmp_path):
    rc, text = run(cache, "status")
    assert rc == 0 and "Dealers:  8" in text
    rc, text = run(cache, "status", "--json")
    assert json.loads(text)["ready"] is True
    rc, text = (
        cli.run(["--data-dir", str(tmp_path / "none"), "status"], out=(o := io.StringIO())),
        o.getvalue(),
    )
    assert rc == 1 and "No FFL data" in text and "ffl-lookup import" in text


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


def test_free_text_search(cache):
    rc, text = run(cache, "search", "foxtrott", "outfiters")
    assert rc == 0 and "Foxtrot Fake Outfitters" in text and "typos" in text


def test_search_with_nothing_to_search_for(cache, capsys):
    rc = cli.run(["--data-dir", cache, "search"], out=io.StringIO())
    assert rc == 2 and "Say what to search for" in capsys.readouterr().err


def test_no_match_hint(cache):
    rc, text = run(cache, "search", "--zip", "00101", "--radius", "1", "--name", "zzz")
    assert rc == 1 and "bigger --radius" in text


def test_import_validate_and_status(tmp_path, fixtures, mini_rows):
    f = tmp_path / "1226-ffl-list_complete.txt"
    f.write_text("\n".join("\t".join(r) for r in mini_rows))
    d = str(tmp_path / "c")
    rc, text = run(d, "validate", str(f))
    assert rc == 0 and "looks like the ATF FFL list" in text and "tab" in text
    assert "1 skipped: a license number part is blank" in text
    out = io.StringIO()
    rc = cli.run(
        ["--data-dir", d, "import", str(f), "--zcta-file", str(fixtures / "mini-zcta.txt")],
        out=out,
    )
    assert rc == 0 and "Loaded 8 dealers" in out.getvalue() and "list 2026-12" in out.getvalue()
    assert "1 dealer without a ZIP centroid" in out.getvalue()
    rc, text = run(d, "import", str(f), "--zcta-file", str(fixtures / "mini-zcta.txt"))
    assert rc == 0 and "already loaded" in text
    rc, text = run(d, "status")
    assert "2026-12" in text and "No ZIP centroid: 1" in text


def test_import_json(tmp_path, fixtures):
    rc, text = run(
        str(tmp_path / "c"),
        "import",
        str(fixtures / "mini-ffl-list.csv"),
        "--zcta-file",
        str(fixtures / "mini-zcta.txt"),
        "--json",
    )
    data = json.loads(text)
    assert rc == 0 and data["updated"] is True and data["import_report"]["rows_loaded"] == 8


def test_validate_bad_file(tmp_path, capsys):
    f = tmp_path / "x.pdf"
    f.write_bytes(b"%PDF-1.4")
    rc = cli.run(["--data-dir", str(tmp_path), "validate", str(f)], out=io.StringIO())
    assert rc == 2 and "is a PDF" in capsys.readouterr().err


def test_license_command(cache):
    rc, text = run(cache, "license", "FFL#", "9-01-001-01-1A-00001")
    assert rc == 0 and "well formed" in text and "Listed: Alpha Fake Arms (DEMO)" in text
    rc, text = run(cache, "license", "9-01-001-01-9Z-00001")
    assert rc == 1 and "may have renewed" in text and "9-01-001-01-1A-00001" in text
    rc, text = run(cache, "license", "9-01-001-01-1A-00099")
    assert rc == 1 and "Not in the loaded list" in text
    rc, text = run(cache, "license", "9-01")
    assert rc == 2 and "partial number" in text
    rc, text = run(cache, "license", "9-02-011-03-4E-00005", "--json")
    data = json.loads(text)
    assert data["found"] is True and data["check"]["transfer_capable"] is False
    assert "street" not in data["listing"]


def test_license_without_a_list_checks_format_only(tmp_path):
    rc, text = run(str(tmp_path / "none"), "license", "9-01-001-01-1A-00001")
    assert rc == 0 and "format only" in text


def test_demo_uses_its_own_folder(tmp_path):
    d = tmp_path / "home"
    rc, text = run(str(d), "demo")
    assert rc == 0 and "140 made-up dealers" in text
    assert not (d / "ffl.sqlite").exists() and (d / "demo" / "ffl.sqlite").exists()
    rc, text = run(str(d / "demo"), "search", "pretend", "armry")
    assert rc == 0 and "(DEMO)" in text


def test_reindex_command(tmp_path, fixtures):
    d = str(tmp_path / "c")
    zcta = str(fixtures / "mini-zcta.txt")
    run(d, "import", str(fixtures / "mini-ffl-list.csv"), "--zcta-file", zcta)
    rc, text = run(d, "reindex", "--zcta-file", zcta)
    assert rc == 0 and "Loaded 8 dealers" in text
    rc, text = run(str(tmp_path / "empty"), "reindex")
    assert rc == 2
