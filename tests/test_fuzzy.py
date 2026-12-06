"""Typo-tolerant name / city / ZIP search and the smart free-text box."""

import pytest

from ffl_lookup import LookupInputError, fuzzy
from ffl_lookup.api import looks_like_license
from ffl_lookup.store import split_text


def names(result):
    return [d.business_name for d in result.dealers]


@pytest.mark.parametrize(
    ("a", "b", "d"),
    [
        ("ARMORY", "ARMORY", 0),
        ("ARMRY", "ARMORY", 1),
        ("AMRORY", "ARMORY", 1),  # swapped letters count once
        ("ARMRYY", "ARMORY", 2),
        ("TACTICAL", "TACTICLA", 1),
        ("ABC", "XYZABC", 3),  # capped at limit + 1
    ],
)
def test_edit_distance(a, b, d):
    assert fuzzy.edit_distance(a, b, 2) == min(d, 3)


def test_words_normalize_accents_ampersands_and_stopwords():
    assert fuzzy.words("Peña & Sons, LLC") == ["PENA", "SONS"]
    assert fuzzy.words("O'Brien's Guns Inc.") == ["OBRIENS", "GUNS"]
    assert fuzzy.words(None) == []


def test_exact_name_words(ffl):
    r = ffl.search(query="foxtrot outfitters")
    assert names(r)[0] == "Foxtrot Fake Outfitters (DEMO)"
    assert r.dealers[0].score == 1.0


def test_typos_still_find_it(ffl):
    assert names(ffl.search(query="foxtrott outfiters"))[0] == "Foxtrot Fake Outfitters (DEMO)"
    assert names(ffl.search(query="charlee gun works"))[0] == "Charlie Fake Gun Works (DEMO)"


def test_prefix_matches(ffl):
    assert names(ffl.search(query="outfit"))[0] == "Foxtrot Fake Outfitters (DEMO)"


def test_city_search_and_ranking_by_words_matched(ffl):
    r = ffl.search(query="aville")
    # Exact city first; one-letter-off cities (Bville, ...) follow with a lower score.
    assert [d.city for d in r.dealers[:3]] == ["Aville"] * 3
    assert r.dealers[0].score == 1.0 and r.dealers[3].score < 1.0
    r = ffl.search(query="hotel aville")
    assert names(r)[0] == "Hotel Fake DD (DEMO)"


def test_licensee_name_is_searched_when_business_name_is_blank(ffl):
    r = ffl.search(query="bravo")
    assert [d.license for d in r.dealers] == ["9-01-001-07-1B-00002"]
    assert r.dealers[0].business_name == "BRAVO FAKE LLC"


def test_zip_inside_free_text(ffl):
    r = ffl.search(query="fake 00105")
    assert [d.city for d in r.dealers] == ["Eville"]
    r = ffl.search(query="00101")
    assert r.total == 3


def test_three_digits_alone_is_a_zip_area_but_not_inside_a_name():
    assert split_text("001") == ([], ["001"])
    assert split_text("store 123") == (["STORE", "123"], [])
    assert split_text("arms 66101-1234") == (["ARMS"], ["66101"])


def test_combines_with_filters(ffl):
    r = ffl.search(query="fake", state="ZZ", transfer_capable=True)
    assert {d.state for d in r.dealers} == {"ZZ"}
    assert all(d.license_type in ("01", "02", "09") for d in r.dealers)
    r = ffl.search(query="fake", zip="00101", radius=10)
    assert r.dealers and all(d.distance_mi is not None for d in r.dealers)


def test_no_match_and_bad_input(ffl):
    assert ffl.search(query="zzqqxx").total == 0
    with pytest.raises(LookupInputError, match="Type a name"):
        ffl.search(query="   ")
    with pytest.raises(LookupInputError, match="Type a name"):
        ffl.search(query="& - .")
    with pytest.raises(LookupInputError, match="too long"):
        ffl.search(query="x" * 201)


def test_score_only_on_free_text_results(ffl):
    assert "score" in ffl.search(query="alpha").to_dict()["results"][0]
    assert "score" not in ffl.search(zip="00101").to_dict()["results"][0]


def test_free_text_license_numbers_go_to_license_search(ffl):
    r = ffl.search(query="FFL# 9\u201301\u2013001\u201301\u20131A\u201300001")
    assert [d.license for d in r.dealers] == ["9-01-001-01-1A-00001"]
    assert r.query["license"] and "query" not in r.query


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1-57-017-01-7M-12345", True),
        ("1 57 017 01 7M 12345", True),
        ("157017017M12345", True),
        ("FFL 1-57", True),
        ("#1-57-017", True),
        ("license 157", True),
        ("66101", False),
        ("acme arms", False),
        ("1911 guns", False),
        ("Lickety Arms", False),
    ],
)
def test_looks_like_license(text, expected):
    assert looks_like_license(text) is expected
