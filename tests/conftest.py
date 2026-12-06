from pathlib import Path

import pytest

from ffl_lookup import FFLLookup

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures():
    return FIX


@pytest.fixture
def ffl(tmp_path):
    """An FFLLookup with the synthetic mini list loaded into a temp cache."""
    lookup = FFLLookup(tmp_path / "cache")
    lookup.update(ffl_file=FIX / "mini-ffl-list.csv", zcta_file=FIX / "mini-zcta.txt", min_rows=1)
    return lookup


def write_xlsx(path: Path, rows: list, numeric_cols=()) -> Path:
    """Write a minimal .xlsx (stdlib only), the way Excel lays it out: shared strings,
    numbers for numeric-looking columns (so leading zeros are lost, as in ATF's file)."""
    import zipfile
    from xml.sax.saxutils import escape

    shared, index = [], {}

    def sid(text):
        if text not in index:
            index[text] = len(shared)
            shared.append(text)
        return index[text]

    def col(i):
        name = ""
        i += 1
        while i:
            i, r = divmod(i - 1, 26)
            name = chr(65 + r) + name
        return name

    sheet_rows = []
    for r, row in enumerate(rows, start=1):
        cells = []
        for c, value in enumerate(row):
            ref = f"{col(c)}{r}"
            if r > 1 and c in numeric_cols and str(value).isdigit():
                cells.append(f'<c r="{ref}"><v>{int(value)}</v></c>')
            elif value != "":
                cells.append(f'<c r="{ref}" t="s"><v>{sid(str(value))}</v></c>')
        sheet_rows.append(f'<row r="{r}">{"".join(cells)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel_ns = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(
            "xl/workbook.xml",
            f'<workbook {ns} {rel_ns}><sheets><sheet name="FFL" sheetId="1" r:id="rId1"/>'
            "</sheets></workbook>",
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="worksheets/sheet1.xml" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>'
            "</Relationships>",
        )
        zf.writestr(
            "xl/sharedStrings.xml",
            f'<sst {ns} count="{len(shared)}">'
            + "".join(f"<si><t>{escape(s)}</t></si>" for s in shared)
            + "</sst>",
        )
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            f"<worksheet {ns}><sheetData>{''.join(sheet_rows)}</sheetData></worksheet>",
        )
    return path


@pytest.fixture
def mini_rows():
    import csv

    with open(FIX / "mini-ffl-list.csv", newline="") as fh:
        return list(csv.reader(fh))
