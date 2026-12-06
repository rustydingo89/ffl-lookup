import datetime as dt

import pytest

from ffl_lookup import FFLLookup, LookupInputError, StoreError, store


def licenses(result):
    return [d.license for d in result.dealers]


def test_build_report_and_status(tmp_path, fixtures):
    lookup = FFLLookup(tmp_path)
    report = lookup.update(
        ffl_file=fixtures / "mini-ffl-list.csv", zcta_file=fixtures / "mini-zcta.txt"
    )
    assert report.dealers == 8
    assert report.skipped_rows == 1
    assert report.zips == 5
    assert report.dealers_without_location == 1  # ZIP 99999 has no centroid
    st = lookup.status()
    assert st.ready and st.dealer_count == 8 and st.list_code == "" and not st.stale


def test_status_when_missing(tmp_path):
    st = FFLLookup(tmp_path / "nothing").status()
    assert not st.ready


def test_search_without_cache(tmp_path):
    with pytest.raises(StoreError, match="ffl-lookup import"):
        FFLLookup(tmp_path / "nothing").search(zip="00101")


def test_search_by_zip(ffl):
    r = ffl.search(zip="00101")
    # ZIP+4 and the zero-stripped ZIP are both normalized to 00101.
    assert sorted(licenses(r)) == sorted(
        ["9-01-001-01-1A-00001", "9-01-001-07-1B-00002", "9-03-100-09-7H-00010"]
    )
    assert r.query["zip"] == "00101"
    assert all(d.distance_mi is None for d in r.dealers)
    assert all(d.street is None and d.phone is None for d in r.dealers)


def test_search_by_zip_prefix(ffl):
    r = ffl.search(zip="001", limit=50)
    assert r.total == 7  # every dealer with a 001xx ZIP; not 99999


def test_nine_digit_zip_is_accepted(ffl):
    assert ffl.search(zip="001021234").total == 1


def test_radius_search_orders_by_distance(ffl):
    r = ffl.search(zip="00101", radius=10)
    # 00102 is ~5.3 miles east; 00103 is ~53 miles east; 00104 ~69 miles north.
    assert licenses(r)[-1] == "9-01-002-01-2C-00003"
    assert [d.distance_mi for d in r.dealers] == sorted(d.distance_mi for d in r.dealers)
    assert r.dealers[-1].distance_mi == pytest.approx(5.3, abs=0.2)
    assert "Distances are ZIP-centroid estimates." in r.notes


def test_radius_boundaries(ffl):
    near = ffl.search(zip="00101", radius=60)
    assert "9-02-010-02-3D-00004" in licenses(near)  # ~53 mi
    assert "9-02-011-03-4E-00005" not in licenses(near)  # ~69 mi
    far = ffl.search(zip="00101", radius=75)
    assert "9-02-011-03-4E-00005" in licenses(far)
    assert "9-02-011-01-5F-00006" not in licenses(far)  # ~345 mi


def test_radius_excludes_dealers_without_a_centroid(ffl):
    r = ffl.search(zip="00101", radius=500, limit=50)
    assert "9-03-100-01-6G-00007" not in licenses(r)


def test_radius_errors(ffl):
    with pytest.raises(LookupInputError, match="needs a ZIP"):
        ffl.search(radius=10, license="9")
    with pytest.raises(LookupInputError, match="not in the ZIP-centroid"):
        ffl.search(zip="99999", radius=10)
    with pytest.raises(LookupInputError, match="between 1 and 500"):
        ffl.search(zip="00101", radius=0)
    with pytest.raises(LookupInputError, match="between 1 and 500"):
        ffl.search(zip="00101", radius=9999)
    with pytest.raises(LookupInputError, match="number of miles"):
        ffl.search(zip="00101", radius="far")


def test_license_full_partial_and_sequence(ffl):
    assert licenses(ffl.search(license="9-02-010-02-3D-00004")) == ["9-02-010-02-3D-00004"]
    assert ffl.search(license="9-02").total == 3
    assert ffl.search(license="9-02-01").total == 3
    assert licenses(ffl.search(license="00004")) == ["9-02-010-02-3D-00004"]
    assert ffl.search(license="X-XX-XXX-07-XX-XXXXX").total == 1
    assert ffl.search(license="9-XX-100").total == 2


def test_license_contains(ffl):
    assert ffl.search(license="010", contains=True).total >= 1
    with pytest.raises(LookupInputError):
        ffl.search(license="01", contains=True)


def test_bad_license_is_an_input_error(ffl):
    with pytest.raises(LookupInputError):
        ffl.search(license="not-a-license!")


def test_combined_filters(ffl):
    assert ffl.search(zip="00101", name="alpha").total == 1
    assert ffl.search(state="zz", limit=50).total == 4
    assert ffl.search(state="ZZ", types=["01"]).total == 2
    assert ffl.search(state="ZZ", types=["1"]).total == 2  # "1" is read as 01


def test_transfer_capable_excludes_curio_collectors(ffl):
    r = ffl.search(state="ZZ", transfer_capable=True, limit=50)
    assert all(d.license_type != "03" for d in r.dealers)
    assert r.total == 3


def test_name_search_matches_licensee_or_business(ffl):
    assert ffl.search(name="BRAVO").total == 1  # licensee name only
    assert ffl.search(name="Gun Works").total == 1  # business name only


def test_name_search_ignores_like_wildcards(ffl):
    assert ffl.search(name="%", state="YY").total == 4  # '%' is stripped, not a wildcard
    assert ffl.search(name="_", state="YY").total == 4


def test_limit_and_truncation(ffl):
    r = ffl.search(state="YY", limit=2)
    assert r.count == 2 and r.total == 4 and r.truncated
    assert ffl.search(state="YY", limit=0).count == 1  # clamps to 1
    assert ffl.search(state="YY", limit=10_000).count == 4
    with pytest.raises(LookupInputError):
        ffl.search(state="YY", limit="many")


def test_need_at_least_one_criterion(ffl):
    with pytest.raises(LookupInputError, match="at least one"):
        ffl.search()


@pytest.mark.parametrize("bad", ["1", "12", "1234", "abcde", "123456"])
def test_bad_zip(ffl, bad):
    with pytest.raises(LookupInputError):
        ffl.search(zip=bad)


def test_bad_state_and_types(ffl):
    with pytest.raises(LookupInputError):
        ffl.search(state="Texas")
    with pytest.raises(LookupInputError):
        ffl.search(zip="00101", types=["zz"])


def test_sql_injection_attempts_are_harmless(ffl):
    for evil in ["' OR 1=1 --", "x'; DROP TABLE dealers;--"]:
        try:
            r = ffl.search(name=evil)
            assert r.total == 0
        except LookupInputError:
            pass
    assert ffl.search(state="YY").total == 4  # table still there


def test_result_is_json_safe(ffl):
    import json

    r = ffl.search(zip="00101", radius=10)
    d = json.loads(json.dumps(r.to_dict()))
    assert d["count"] == r.count
    assert d["results"][0]["license"] == r.dealers[0].license
    assert "disclaimer" in d and d["data"]["ready"] is True
    assert d["query"] == {"zip": "00101", "radius_mi": 10.0, "limit": 25}


def test_stale_cache_adds_a_note(tmp_path, fixtures):
    old = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=60)
    db = tmp_path / "ffl.sqlite"
    store.build(db, fixtures / "mini-ffl-list.csv", fixtures / "mini-zcta.txt", now=old)
    r = FFLLookup(tmp_path).search(zip="00101")
    assert any("days old" in n for n in r.notes)
    assert r.data.stale


def test_update_skips_when_fresh(ffl, fixtures):
    assert (
        ffl.update(
            max_age_days=30,
            ffl_file=fixtures / "mini-ffl-list.csv",
            zcta_file=fixtures / "mini-zcta.txt",
        )
        is None
    )


def test_bad_file_keeps_the_old_cache(ffl, tmp_path, fixtures):
    junk = tmp_path / "junk.csv"
    junk.write_text("a,b,c\n1,2,3\n")
    with pytest.raises(StoreError, match="missing columns"):
        ffl.update(ffl_file=junk, zcta_file=fixtures / "mini-zcta.txt")
    assert ffl.search(state="YY").total == 4
    assert not list(ffl.data_dir.glob("*.building"))


def test_min_rows_guard_keeps_the_old_cache(ffl, fixtures):
    with pytest.raises(StoreError, match="minimum"):
        ffl.update(
            ffl_file=fixtures / "mini-ffl-list.csv",
            zcta_file=fixtures / "mini-zcta.txt",
            min_rows=100,
        )
    assert ffl.status().dealer_count == 8


def test_missing_local_files(ffl, tmp_path, fixtures):
    with pytest.raises(StoreError, match="No such file"):
        ffl.update(ffl_file=tmp_path / "nope.csv")
    with pytest.raises(StoreError, match="No such file"):
        ffl.update(ffl_file=fixtures / "mini-ffl-list.csv", zcta_file=tmp_path / "nope.txt")


def test_corrupt_cache_is_reported(tmp_path):
    (tmp_path / "ffl.sqlite").write_bytes(b"this is not sqlite")
    with pytest.raises(StoreError):
        FFLLookup(tmp_path).search(zip="00101")


def test_library_exports():
    import ffl_lookup

    for name in ["FFLLookup", "SearchResult", "Dealer", "LookupInputError", "FetchError"]:
        assert hasattr(ffl_lookup, name)


def test_blank_business_name_falls_back_to_the_licensee_name(ffl):
    d = ffl.search(license="00002").dealers[0]
    assert d.business_name == "BRAVO FAKE LLC"


def test_include_addresses(ffl):
    d = ffl.search(license="00001", include_addresses=True).dealers[0]
    assert d.street == "1 Test St" and d.phone == "(555) 010-0001"
    assert d.mail_city == "Aville" and d.lat == 40.0
    assert "street" in d.to_dict()
    plain = ffl.search(license="00001").to_dict()
    assert "street" not in plain["results"][0]
    assert any("home" in n for n in plain["notes"])
