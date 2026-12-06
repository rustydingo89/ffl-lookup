"""Importing the monthly ATF list in every shape ATF has published it."""

import datetime as dt
import io
import sqlite3
import zipfile

import pytest
from conftest import write_xlsx

from ffl_lookup import FFLLookup, StoreError, atflist, store


def write_delimited(path, rows, delim, encoding="utf-8", newline="\n"):
    with open(path, "w", encoding=encoding, newline="") as fh:
        for row in rows:
            fh.write(delim.join(row) + newline)
    return path


def test_tab_separated_txt_is_the_current_atf_format(tmp_path, mini_rows, fixtures):
    f = write_delimited(tmp_path / "0126-ffl-list_complete.txt", mini_rows, "\t", newline="\r\n")
    rep = FFLLookup(tmp_path / "c").import_list(f, zcta_file=fixtures / "mini-zcta.txt")
    assert rep.dealers == 8 and rep.list_code == "0126"
    assert rep.import_report["format"] == "tab"
    st = FFLLookup(tmp_path / "c").status()
    assert st.list_code == "0126" and st.list_month == "2026-01" and st.format == "tab"


@pytest.mark.parametrize(("delim", "fmt"), [(",", "csv"), ("|", "pipe"), (";", "semicolon")])
def test_other_delimiters(tmp_path, mini_rows, delim, fmt):
    rep = atflist.inspect(write_delimited(tmp_path / "x.txt", mini_rows, delim))
    assert rep.format == fmt and rep.rows_loaded == 8


def test_windows_1252_names_survive(tmp_path, mini_rows, fixtures):
    rows = [
        *mini_rows[:2],
        [
            "9",
            "01",
            "001",
            "01",
            "1A",
            "00099",
            "PEÑA FAKE LLC",
            "Peña Fake Arms (DEMO)",
            "1 Test St",
            "Aville",
            "YY",
            "00101",
            "",
            "",
            "",
            "",
            "",
        ],
    ]
    f = write_delimited(tmp_path / "cp.csv", rows, ",", encoding="cp1252")
    lookup = FFLLookup(tmp_path / "c")
    rep = lookup.import_list(f, zcta_file=fixtures / "mini-zcta.txt")
    assert rep.import_report["encoding"] == "cp1252"
    names = [d.business_name for d in lookup.search(license="00099").dealers]
    assert names == ["Peña Fake Arms (DEMO)"]


def test_utf8_bom_and_spaced_lowercase_headers(tmp_path, mini_rows):
    header = [h.replace("_", " ").title() for h in mini_rows[0]]  # "Lic Regn", ...
    f = tmp_path / "x.csv"
    f.write_bytes(
        b"\xef\xbb\xbf" + "\n".join(",".join(r) for r in [header, *mini_rows[1:]]).encode()
    )
    rep = atflist.inspect(f)
    assert rep.encoding == "utf-8-sig" and rep.rows_loaded == 8 and not rep.columns_missing


def test_xlsx_with_numbers_that_lost_their_leading_zeros(tmp_path, mini_rows, fixtures):
    # Excel stores 01, 001 and 00101 as numbers: 1, 1, 101.
    f = write_xlsx(tmp_path / "0126-ffl-list_complete.xlsx", mini_rows, numeric_cols=range(0, 17))
    lookup = FFLLookup(tmp_path / "c")
    rep = lookup.import_list(f, zcta_file=fixtures / "mini-zcta.txt")
    assert rep.dealers == 8 and rep.import_report["format"] == "xlsx"
    r = lookup.search(zip="00101")
    assert "9-01-001-01-1A-00001" in [d.license for d in r.dealers]


def test_zip_of_one_list(tmp_path, mini_rows):
    f = tmp_path / "list.zip"
    with zipfile.ZipFile(f, "w") as zf:
        zf.writestr("0126-ffl-list_complete.txt", "\n".join("\t".join(r) for r in mini_rows))
    rep = atflist.inspect(f)
    assert rep.format == "zip:tab" and rep.rows_loaded == 8


def test_zip_with_several_lists_is_refused(tmp_path):
    f = tmp_path / "two.zip"
    with zipfile.ZipFile(f, "w") as zf:
        zf.writestr("a.txt", "x")
        zf.writestr("b.txt", "y")
    with pytest.raises(atflist.ListFormatError, match="2 list files"):
        atflist.inspect(f)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", "is empty"),
        (b"   \n\n", "is empty"),
        (b"%PDF-1.7 ...", "is a PDF"),
        (b"<!DOCTYPE html><html><body>Access denied</body></html>", "web page"),
        (b"\x00\x01\x02binary", "not a text"),
        (b"name,city\nAcme,Town\n", "missing columns: LIC_REGN"),
    ],
)
def test_files_that_are_not_the_list(tmp_path, content, message):
    f = tmp_path / "bad.csv"
    f.write_bytes(content)
    with pytest.raises(atflist.ListFormatError, match=message):
        atflist.inspect(f)


def test_missing_columns_message_lists_what_was_found(tmp_path):
    f = tmp_path / "bad.csv"
    f.write_text("name,city\nAcme,Town\n")
    with pytest.raises(atflist.ListFormatError, match="first columns in the file are: NAME, CITY"):
        atflist.inspect(f)


def test_folder_and_missing_file(tmp_path):
    with pytest.raises(StoreError, match="is a folder"):
        FFLLookup(tmp_path / "c").import_list(tmp_path)
    with pytest.raises(StoreError, match="No such file"):
        FFLLookup(tmp_path / "c").import_list(tmp_path / "nope.txt")
    with pytest.raises(StoreError, match="is a folder"):
        FFLLookup(tmp_path / "c").update(ffl_file=tmp_path)


def test_stats_duplicates_and_skips(tmp_path, mini_rows):
    rows = [*mini_rows, mini_rows[1], ["9", "01", "001", "01", "1A", "ABCDE"]]
    rep = atflist.inspect(write_delimited(tmp_path / "x.csv", rows, ","))
    assert rep.rows_loaded == 8 and rep.duplicates == 1 and rep.rows_skipped == 2
    assert rep.skipped_reasons == {
        "a license number part is blank": 1,
        "the license number parts are malformed": 1,
    }
    assert rep.by_type == {"01": 4, "02": 1, "03": 1, "07": 1, "09": 1}
    assert rep.by_state == {"YY": 4, "ZZ": 4}
    assert [p.line for p in rep.sample_problems] == [10, 12]
    assert any("partial or single-state" in w for w in rep.warnings)


def test_header_only_file_is_refused_and_keeps_the_cache(ffl, tmp_path, mini_rows, fixtures):
    before = ffl.status().dealer_count
    f = write_delimited(tmp_path / "hdr.csv", mini_rows[:1], ",")
    with pytest.raises(StoreError, match="Only 0 dealers"):
        ffl.import_list(f, zcta_file=fixtures / "mini-zcta.txt", force=True)
    assert ffl.status().dealer_count == before


def test_bad_file_fails_before_any_download(tmp_path, monkeypatch):
    def no_download(*a, **k):
        raise AssertionError("must not download the Census file for a bad list")

    monkeypatch.setattr(FFLLookup, "_cached_zcta", no_download)
    f = tmp_path / "empty.csv"
    f.write_text("")
    lookup = FFLLookup(tmp_path / "c")
    with pytest.raises(StoreError, match="empty"):
        lookup.import_list(f)
    with pytest.raises(StoreError, match="empty"):
        lookup.update(ffl_file=f)
    assert not (tmp_path / "c" / "raw" / "empty.csv").exists()


def test_same_file_is_not_rebuilt_unless_forced(tmp_path, fixtures):
    lookup = FFLLookup(tmp_path / "c")
    zcta = fixtures / "mini-zcta.txt"
    first = lookup.import_list(fixtures / "mini-ffl-list.csv", zcta_file=zcta)
    assert not first.unchanged
    built = lookup.status().built_at
    again = lookup.import_list(fixtures / "mini-ffl-list.csv", zcta_file=zcta)
    assert again.unchanged and again.dealers == 8 and lookup.status().built_at == built
    forced = lookup.import_list(fixtures / "mini-ffl-list.csv", zcta_file=zcta, force=True)
    assert not forced.unchanged


def test_import_report_is_saved_with_the_cache(ffl):
    rep = ffl.import_report()
    assert rep["rows_loaded"] == 8 and rep["file"] == "mini-ffl-list.csv"


def test_reindex_rebuilds_from_the_kept_copy(tmp_path, fixtures, mini_rows):
    src = write_delimited(tmp_path / "1226-ffl-list_complete.txt", mini_rows, "\t")
    lookup = FFLLookup(tmp_path / "c")
    lookup.import_list(src, zcta_file=fixtures / "mini-zcta.txt")
    src.unlink()  # the download is gone; the kept copy is enough
    rep = lookup.reindex(zcta_file=fixtures / "mini-zcta.txt")
    assert rep.dealers == 8 and rep.ffl_source == "1226-ffl-list_complete.txt"


def test_reindex_without_a_saved_list(tmp_path):
    with pytest.raises(StoreError, match="no saved list"):
        FFLLookup(tmp_path / "c").reindex()


def test_old_cache_version_says_how_to_rebuild(ffl):
    con = sqlite3.connect(ffl.db_path)
    con.execute("UPDATE meta SET value = '2' WHERE key = 'schema'")
    con.commit()
    con.close()
    st = ffl.status()
    assert not st.ready and "ffl-lookup reindex" in st.message


def test_old_cache_reindex_works(tmp_path, fixtures):
    lookup = FFLLookup(tmp_path / "c")
    lookup.import_list(fixtures / "mini-ffl-list.csv", zcta_file=fixtures / "mini-zcta.txt")
    con = sqlite3.connect(lookup.db_path)
    con.execute("UPDATE meta SET value = '2' WHERE key = 'schema'")
    con.commit()
    con.close()
    assert lookup.reindex(zcta_file=fixtures / "mini-zcta.txt").dealers == 8
    assert lookup.status().ready


def test_raw_folder_keeps_only_recent_lists(tmp_path, fixtures, mini_rows):
    lookup = FFLLookup(tmp_path / "c")
    for i, code in enumerate(["0926", "1026", "1126", "1226"]):
        rows = [*mini_rows[:2], [*mini_rows[2][:5], f"0010{i}", *mini_rows[2][6:]]]
        f = write_delimited(tmp_path / f"{code}-ffl-list_complete.txt", rows, "\t")
        lookup.import_list(f, zcta_file=fixtures / "mini-zcta.txt")
    kept = sorted(p.name for p in (tmp_path / "c" / "raw").iterdir())
    assert len(kept) == 2 and "1226-ffl-list_complete.txt" in kept


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("0126-ffl-list_complete.txt", "0126"),
        ("1126-ffl-list.csv", "1126"),
        ("0126-ffl-list_complete.xlsx", "0126"),
        ("ffl-list-0326.txt", "0326"),
        ("0000-ffl-list.csv", ""),
        ("1326-ffl-list.csv", ""),
        ("my-dealers.csv", ""),
    ],
)
def test_list_code_from_name(name, code):
    assert atflist.list_code_from_name(name) == code


def test_month_warnings():
    rep = atflist.ImportReport("x", rows_loaded=100_000, list_code="0126", list_month="2026-01")
    atflist._finish(rep, today=dt.date(2026, 12, 6))
    assert any("11 months old" in w for w in rep.warnings)
    rep = atflist.ImportReport("x", rows_loaded=100_000, list_code="0127", list_month="2027-01")
    atflist._finish(rep, today=dt.date(2026, 12, 6))
    assert any("future" in w for w in rep.warnings)
    rep = atflist.ImportReport("x", rows_loaded=100_000, list_code="1126", list_month="2026-11")
    atflist._finish(rep, today=dt.date(2026, 12, 6))
    assert rep.warnings == []


def test_phone_formats():
    assert atflist.format_phone("5550100001") == "(555) 010-0001"
    assert atflist.format_phone("1-555-010-0001") == "(555) 010-0001"
    assert atflist.format_phone("") == ""
    assert store.format_phone("555 0100") == "5550100"


def test_xlsx_with_a_doctype_is_refused(tmp_path):
    f = tmp_path / "evil.xlsx"
    with zipfile.ZipFile(f, "w") as zf:
        zf.writestr("xl/workbook.xml", "<workbook/>")
        zf.writestr("xl/worksheets/sheet1.xml", '<!DOCTYPE x [<!ENTITY a "b">]><worksheet/>')
    with pytest.raises(atflist.ListFormatError, match="unexpected XML"):
        atflist.inspect(f)


def test_damaged_xlsx(tmp_path):
    f = tmp_path / "bad.xlsx"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("xl/workbook.xml", "<workbook/>")
    f.write_bytes(buf.getvalue())
    with pytest.raises(atflist.ListFormatError, match="No worksheet"):
        atflist.inspect(f)
