import pytest

from ffl_lookup import licenses
from ffl_lookup.licenses import LicenseError, parse_query


def test_format_license_pads_and_uppercases():
    assert licenses.format_license("9", "1", "1", "1", "1a", "7") == "9-01-001-01-1A-00007"


@pytest.mark.parametrize(
    "text",
    ["9-01-001-01-1A-00001", "9 01 001 01 1a 00001", "9.01.001.01.1A.00001", "901001011A00001"],
)
def test_full_number_in_many_formats(text):
    q = parse_query(text)
    assert q.exact
    assert q.like_pattern() == "9-01-001-01-1A-00001"
    assert q.matches("9-01-001-01-1A-00001")
    assert not q.matches("9-01-001-01-1A-00002")


def test_leading_parts_are_a_prefix():
    q = parse_query("9-01")
    assert not q.exact
    assert q.like_pattern() == "9-01%"
    assert q.matches("9-01-002-01-2C-00003")
    assert not q.matches("9-02-010-02-3D-00004")


def test_last_part_may_be_cut_short():
    q = parse_query("9-02-01")
    assert q.like_pattern() == "9-02-01%"
    assert q.matches("9-02-010-02-3D-00004")
    assert q.matches("9-02-011-03-4E-00005")
    assert not q.matches("9-02-001-02-3D-00004")


def test_compact_partial():
    q = parse_query("90100")
    # five digits alone is a sequence number...
    assert q.mode == "sequence"
    q = parse_query("9010")
    assert q.parts == ("9", "01", "0")


def test_sequence_number_alone():
    q = parse_query("00004")
    assert q.mode == "sequence"
    assert q.like_pattern() == "%-00004"
    assert q.matches("9-02-010-02-3D-00004")
    assert not q.matches("9-02-010-02-3D-00005")


@pytest.mark.parametrize(
    "wild", ["X-XX-XXX-XX-XX-00004", "*-**-***-**-**-00004", "x-xx-xxx-xx-xx-00004"]
)
def test_wildcards(wild):
    q = parse_query(wild)
    assert q.like_pattern() == "_-__-___-__-__-00004"
    assert q.matches("9-02-010-02-3D-00004")
    assert not q.matches("9-02-010-02-3D-00005")


def test_wildcard_in_the_middle():
    q = parse_query("9-XX-010-01")
    assert q.matches("9-02-010-01-3D-00004")
    assert not q.matches("9-02-011-01-3D-00004")
    assert q.like_pattern() == "9-__-010-01%"


def test_trailing_wildcards_are_dropped():
    assert parse_query("9-01-XXX").like_pattern() == "9-01%"


def test_contains_mode():
    q = parse_query("010-02", contains=True)
    assert q.mode == "contains"
    assert q.matches("9-02-010-02-3D-00004")
    assert q.like_pattern() == "%01002%" or q.like_pattern().startswith("%")


@pytest.mark.parametrize(
    "bad", ["", "   ", "abc;DROP", "1-2-3-4-5-6-7", "9-01-0011", "9-01-001-01-ZZ", "a" * 50]
)
def test_bad_input(bad):
    with pytest.raises(LicenseError):
        parse_query(bad)


def test_like_metacharacters_are_escaped():
    # '%' and '_' are not valid license characters, except '_' as a separator.
    with pytest.raises(LicenseError):
        parse_query("9%")
    q = parse_query("010", contains=True)
    assert "\\" not in q.like_pattern()


def test_license_types_cover_transfer_types():
    assert set(licenses.TRANSFER_TYPES) <= set(licenses.LICENSE_TYPES)
    assert "03" not in licenses.TRANSFER_TYPES
