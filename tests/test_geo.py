import io
import zipfile

import pytest

from ffl_lookup import geo


def test_haversine_known_distance():
    # One degree of latitude is about 69 miles.
    assert geo.haversine_mi(40, -100, 41, -100) == pytest.approx(69.1, abs=0.2)
    assert geo.haversine_mi(40, -100, 40, -100) == 0


def test_bounding_box_contains_circle():
    lat, lon, r = 40.0, -100.0, 50.0
    lo_lat, hi_lat, lo_lon, hi_lon = geo.bounding_box(lat, lon, r)
    # Points exactly r miles away due north/east must be inside the box.
    north = lat + r / 69.0
    assert lo_lat < lat < hi_lat and north <= hi_lat + 1e-9
    east_lon = lon + 0.99 * (hi_lon - lon)
    assert geo.haversine_mi(lat, lon, lat, east_lon) <= r * 1.01


def test_bounding_box_near_pole_spans_all_longitudes():
    box = geo.bounding_box(89.9, 10.0, 100)
    assert box[2:] == (-180.0, 180.0)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("66101", "66101"),
        ("661011234", "66101"),
        ("66101-1234", "66101"),
        ("6101", "06101"),
        ("1010000", "00101"),
        ("12345678", "01234"),
        ("123456", "00012"),
        ("12", None),
        ("10100000", "01010"),
        ("abc", None),
        (None, None),
        ("", None),
    ],
)
def test_normalize_zip(raw, expected):
    assert geo.normalize_zip(raw) == expected


def test_read_centroids_txt_and_zip(tmp_path, fixtures):
    txt = fixtures / "mini-zcta.txt"
    rows = list(geo.read_centroids(txt))
    assert rows[0] == ("00101", 40.0, -100.0)
    assert len(rows) == 5

    zpath = tmp_path / "gaz.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("2099_Gaz_zcta_national.txt", txt.read_text())
    assert list(geo.read_centroids(zpath)) == rows


def test_read_centroids_rejects_other_files(tmp_path):
    bad = tmp_path / "bad.txt"
    bad.write_text("a\tb\n1\t2\n")
    with pytest.raises(ValueError):
        list(geo.read_centroids(bad))


def test_read_centroids_skips_junk_rows(tmp_path):
    f = tmp_path / "g.txt"
    f.write_text("GEOID\tINTPTLAT\tINTPTLONG\n00101\t40.0\t-100.0\nxx\tnope\tnope\n00102\t1\n")
    assert list(geo.read_centroids(f)) == [("00101", 40.0, -100.0)]


def test_zip_without_txt(tmp_path):
    z = tmp_path / "x.zip"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("readme.md", "hi")
    z.write_bytes(buf.getvalue())
    with pytest.raises(ValueError):
        list(geo.read_centroids(z))


def test_pipe_delimited_newer_vintage(tmp_path):
    f = tmp_path / "g.txt"
    f.write_text(
        "GEOID|GEOIDFQ|ALAND|AWATER|ALAND_SQMI|AWATER_SQMI|INTPTLAT|INTPTLONG\n"
        "00101|860Z200US00101|1|0|0|0|40.5|-100.25\n"
    )
    assert list(geo.read_centroids(f)) == [("00101", 40.5, -100.25)]
