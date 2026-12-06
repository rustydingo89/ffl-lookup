"""Read and validate the monthly ATF FFL list you download from atf.gov.

ATF has published the list in a few shapes over the years, and all of them are
accepted here:

* ``MMYY-ffl-list_complete.txt``: tab separated (the current monthly file)
* ``MMYY-ffl-list.csv``: comma separated (older files, and most re-exports)
* ``MMYY-ffl-list_complete.xlsx``: the Excel version of the same list
* any of the above inside a ``.zip``, a single state's list, or a file whose
  header uses spaces (``Lic Regn``) instead of underscores

The text encoding is detected (UTF-8 with or without a BOM, else Windows-1252),
so accented names come through intact. :func:`inspect` checks a file without
touching the cache and returns an :class:`ImportReport` with the format, the
column check and row statistics. :func:`iter_dealers` yields the cleaned rows
that :func:`ffl_lookup.store.build` loads.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

from . import geo, licenses

REQUIRED_COLUMNS = (
    "LIC_REGN",
    "LIC_DIST",
    "LIC_CNTY",
    "LIC_TYPE",
    "LIC_XPRDTE",
    "LIC_SEQN",
)
# Not required, but a list without them is not much use. Missing ones become warnings.
EXPECTED_COLUMNS = (
    "LICENSE_NAME",
    "BUSINESS_NAME",
    "PREMISE_STREET",
    "PREMISE_CITY",
    "PREMISE_STATE",
    "PREMISE_ZIP_CODE",
    "MAIL_STREET",
    "MAIL_CITY",
    "MAIL_STATE",
    "MAIL_ZIP_CODE",
    "VOICE_PHONE",
)
# A complete monthly list has well over 100,000 licensees. Far fewer usually means a
# single-state list, which is fine to load but worth saying.
COMPLETE_LIST_ROWS = 50_000
MAX_SAMPLE_PROBLEMS = 10
_LICENSE_RE = re.compile(r"\d-\d\d-\d\d\d-\d\d-[0-9A-Z]{2}-\d{5}")
_CODE_RE = re.compile(r"(?<!\d)(\d{2})(\d{2})(?!\d)")


class ListFormatError(ValueError):
    """The file is not an ATF FFL list we can read. The message says why, in plain words."""


@dataclass
class Problem:
    line: int
    reason: str

    def to_dict(self) -> dict:
        return {"line": self.line, "reason": self.reason}


@dataclass
class ImportReport:
    """What :func:`inspect` (or an import) found in a list file."""

    file: str
    format: str = ""
    encoding: str = ""
    sha256: str = ""
    size_bytes: int = 0
    list_code: str = ""
    list_month: str = ""
    columns_found: list = field(default_factory=list)
    columns_missing: list = field(default_factory=list)
    rows_read: int = 0
    rows_loaded: int = 0
    rows_skipped: int = 0
    duplicates: int = 0
    without_zip: int = 0
    skipped_reasons: dict = field(default_factory=dict)
    by_type: dict = field(default_factory=dict)
    by_state: dict = field(default_factory=dict)
    sample_problems: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.columns_missing and self.rows_loaded > 0

    def to_dict(self) -> dict:
        return {
            "file": self.file,
            "ok": self.ok,
            "format": self.format,
            "encoding": self.encoding,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "list_code": self.list_code,
            "list_month": self.list_month,
            "columns_found": self.columns_found,
            "columns_missing": self.columns_missing,
            "rows_read": self.rows_read,
            "rows_loaded": self.rows_loaded,
            "rows_skipped": self.rows_skipped,
            "duplicates": self.duplicates,
            "without_zip": self.without_zip,
            "skipped_reasons": self.skipped_reasons,
            "by_type": self.by_type,
            "by_state": self.by_state,
            "sample_problems": [p.to_dict() for p in self.sample_problems],
            "warnings": self.warnings,
        }


# --------------------------------------------------------------------------- file names


def list_code_from_name(filename: str) -> str:
    """The ``MMYY`` month code from names like ``0126-ffl-list_complete.txt``, else ``""``."""
    name = Path(filename).name
    m = _CODE_RE.match(name) or (_CODE_RE.search(name) if "ffl" in name.lower() else None)
    if not m:
        return ""
    month = int(m.group(1))
    return m.group(0) if 1 <= month <= 12 else ""


def list_month(code: str) -> str:
    """``"0126"`` -> ``"2026-01"``."""
    if not re.fullmatch(r"\d{4}", code or ""):
        return ""
    return f"20{code[2:]}-{code[:2]}"


# --------------------------------------------------------------------------- reading


def _normalize_header(name: str) -> str:
    name = (name or "").replace("\ufeff", "").strip().strip('"').strip()
    return re.sub(r"[\s\-.]+", "_", name).upper()


def _decode(data: bytes) -> tuple:
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace"), "utf-8-sig"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp1252"), "cp1252"
    except UnicodeDecodeError:
        return data.decode("latin-1"), "latin-1"


def _sniff_delimiter(first_line: str) -> str:
    counts = {d: first_line.count(d) for d in ("\t", ",", "|", ";")}
    best = max(counts, key=counts.get)
    return best if counts[best] else ","


def _looks_binary(data: bytes) -> bool:
    head = data[:4096]
    return b"\x00" in head


_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _col_index(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref or "")
    if not letters:
        return -1
    n = 0
    for ch in letters.group(0):
        n = n * 26 + (ord(ch) - 64)
    return n - 1


MAX_UNZIPPED_BYTES = 1_000_000_000


def _safe_part(zf: zipfile.ZipFile, name: str):
    """Open one XML part of a workbook, refusing DTDs and entities (no XML bombs)."""
    with zf.open(name) as fh:
        head = fh.read(4096)
    if b"<!DOCTYPE" in head or b"<!ENTITY" in head:
        raise ListFormatError("This .xlsx file has unexpected XML declarations; refusing it.")
    return zf.open(name)


def _xlsx_rows(data: bytes):
    """Yield each row of the first worksheet as a list of strings (stdlib only)."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ListFormatError("This .xlsx file is damaged or not really an Excel file.") from exc
    if sum(i.file_size for i in zf.infolist()) > MAX_UNZIPPED_BYTES:
        raise ListFormatError("This .xlsx file unpacks to more than 1 GB; refusing it.")
    with zf:
        names = set(zf.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            with _safe_part(zf, "xl/sharedStrings.xml") as fh:
                for _, el in ET.iterparse(fh):  # noqa: S314 - DTDs refused in _safe_part
                    if el.tag == f"{{{_NS['m']}}}si":
                        shared.append("".join(t.text or "" for t in el.iter(f"{{{_NS['m']}}}t")))
                        el.clear()
        sheet = _first_sheet(zf, names)
        with _safe_part(zf, sheet) as fh:
            for _, el in ET.iterparse(fh):  # noqa: S314 - DTDs refused in _safe_part
                if el.tag != f"{{{_NS['m']}}}row":
                    continue
                cells = {}
                for c in el.findall("m:c", _NS):
                    idx = _col_index(c.get("r", ""))
                    kind = c.get("t")
                    if kind == "inlineStr":
                        value = "".join(t.text or "" for t in c.iter(f"{{{_NS['m']}}}t"))
                    else:
                        v = c.find("m:v", _NS)
                        value = v.text if v is not None and v.text is not None else ""
                        if kind == "s" and value.isdigit() and int(value) < len(shared):
                            value = shared[int(value)]
                        elif kind not in ("s", "str") and re.fullmatch(r"-?\d+\.0+", value):
                            value = value.split(".")[0]
                    if idx < 0:
                        idx = len(cells)
                    cells[idx] = value
                el.clear()
                if cells:
                    yield [cells.get(i, "") for i in range(max(cells) + 1)]


def _first_sheet(zf: zipfile.ZipFile, names: set) -> str:
    try:
        wb = ET.parse(_safe_part(zf, "xl/workbook.xml")).getroot()  # noqa: S314
        first = wb.find("m:sheets/m:sheet", _NS)
        rid = first.get(f"{{{_REL_NS}}}id") if first is not None else None
        rels = ET.parse(_safe_part(zf, "xl/_rels/workbook.xml.rels")).getroot()  # noqa: S314
        for rel in rels:
            if rel.get("Id") == rid:
                target = rel.get("Target", "").lstrip("/")
                path = target if target.startswith("xl/") else f"xl/{target}"
                if path in names:
                    return path
    except (KeyError, ET.ParseError):
        pass
    sheets = sorted(n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
    if not sheets:
        raise ListFormatError("No worksheet found in this .xlsx file.")
    return sheets[0]


@dataclass
class _Opened:
    rows: object  # iterator of lists of strings, header first
    format: str
    encoding: str
    sha256: str
    size: int


def _open(path: Path) -> _Opened:
    if path.is_dir():
        raise ListFormatError(f"{path} is a folder. Pass the list file itself.")
    if not path.is_file():
        raise ListFormatError(f"No such file: {path}")
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    size = len(data)
    if not data.strip():
        raise ListFormatError(f"{path.name} is empty. Download the list again from atf.gov.")
    label = ""
    if data[:2] == b"PK" and zipfile.is_zipfile(io.BytesIO(data)):
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
            if "xl/workbook.xml" in names:
                return _Opened(_xlsx_rows(data), "xlsx", "", digest, size)
            members = [
                n
                for n in zf.namelist()
                if n.lower().endswith((".txt", ".csv", ".xlsx")) and not n.startswith("__MACOSX")
            ]
            if len(members) != 1:
                raise ListFormatError(
                    f"{path.name} is a .zip with {len(members)} list files in it. "
                    "Unzip it and pass the one you want."
                )
            data = zf.read(members[0])
            label = "zip:"
            if members[0].lower().endswith(".xlsx"):
                return _Opened(_xlsx_rows(data), "zip:xlsx", "", digest, size)
    if data[:5] == b"%PDF-":
        raise ListFormatError(
            f"{path.name} is a PDF (probably the 'FFL types by state' summary). "
            "Download the complete listing in .txt or .xlsx form instead."
        )
    if _looks_binary(data):
        raise ListFormatError(f"{path.name} is not a text, CSV or Excel file.")
    text, encoding = _decode(data)
    head = text.lstrip()[:200].lower()
    if head.startswith(("<!doctype", "<html", "<?xml")):
        raise ListFormatError(
            f"{path.name} is a web page, not the list. ATF sometimes serves an error page; "
            "download the list again from the Federal Firearms Listings page in your browser."
        )
    first = text.split("\n", 1)[0]
    delim = _sniff_delimiter(first)
    fmt = {"\t": "tab", ",": "csv", "|": "pipe", ";": "semicolon"}[delim]
    return _Opened(
        csv.reader(io.StringIO(text, newline=""), delimiter=delim),
        label + fmt,
        encoding,
        digest,
        size,
    )


def _clean(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "").strip())


def format_phone(value: str | None) -> str:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) == 10:
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return digits


def read(path: str | Path):
    """Open a list file and return ``(report, rows)``.

    ``rows`` yields one tuple per usable licensee, in the column order
    :mod:`ffl_lookup.store` inserts. ``report`` fills in as ``rows`` is
    consumed. Raises :class:`ListFormatError` when the file cannot be the list.
    """
    path = Path(path)
    opened = _open(path)
    code = list_code_from_name(path.name)
    report = ImportReport(
        file=path.name,
        format=opened.format,
        encoding=opened.encoding,
        sha256=opened.sha256,
        size_bytes=opened.size,
        list_code=code,
        list_month=list_month(code),
    )
    rows = iter(opened.rows)
    header = None
    line = 0
    for raw in rows:
        line += 1
        if any(cell.strip() for cell in raw):
            header = [_normalize_header(h) for h in raw]
            break
    if header is None:
        raise ListFormatError(f"{path.name} has no header row. Is this the right file?")
    index = {}
    for i, name in enumerate(header):
        index.setdefault(name, i)
    report.columns_found = [h for h in header if h]
    report.columns_missing = [c for c in REQUIRED_COLUMNS if c not in index]
    if report.columns_missing:
        found = ", ".join(report.columns_found[:6]) or "none"
        raise ListFormatError(
            "This does not look like the ATF FFL list; missing columns: "
            + ", ".join(report.columns_missing)
            + f". The first columns in the file are: {found}."
        )
    missing_extra = [c for c in EXPECTED_COLUMNS if c not in index]
    if missing_extra:
        report.warnings.append("Columns not in this file: " + ", ".join(missing_extra) + ".")
    return report, _rows(report, rows, index, line)


def _rows(report: ImportReport, rows, index: dict, line: int):
    def col(raw, name):
        i = index.get(name)
        return raw[i] if i is not None and i < len(raw) else ""

    seen = set()
    reasons = Counter()
    types = Counter()
    states = Counter()

    def skip(at: int, reason: str) -> None:
        report.rows_skipped += 1
        reasons[reason] += 1
        if len(report.sample_problems) < MAX_SAMPLE_PROBLEMS:
            report.sample_problems.append(Problem(at, reason))

    for raw in rows:
        line += 1
        if not any(cell.strip() for cell in raw):
            continue
        report.rows_read += 1
        parts = [col(raw, c).strip() for c in REQUIRED_COLUMNS]
        if not all(parts):
            skip(line, "a license number part is blank")
            continue
        number = licenses.format_license(*parts)
        if not _LICENSE_RE.fullmatch(number):
            skip(line, "the license number parts are malformed")
            continue
        if number in seen:
            report.duplicates += 1
            continue
        seen.add(number)
        ltype = number.split("-")[3]
        state = _clean(col(raw, "PREMISE_STATE")).upper()
        zip5 = geo.normalize_zip(col(raw, "PREMISE_ZIP_CODE"))
        if not zip5:
            report.without_zip += 1
        types[ltype] += 1
        states[state or "?"] += 1
        report.rows_loaded += 1
        yield (
            number,
            ltype,
            number.split("-")[4],
            _clean(col(raw, "LICENSE_NAME")),
            _clean(col(raw, "BUSINESS_NAME")),
            _clean(col(raw, "PREMISE_STREET")),
            _clean(col(raw, "PREMISE_CITY")),
            state,
            zip5,
            format_phone(col(raw, "VOICE_PHONE")),
            _clean(col(raw, "MAIL_STREET")),
            _clean(col(raw, "MAIL_CITY")),
            _clean(col(raw, "MAIL_STATE")).upper(),
            geo.normalize_zip(col(raw, "MAIL_ZIP_CODE")),
        )
    report.skipped_reasons = dict(reasons.most_common())
    report.by_type = dict(sorted(types.items()))
    report.by_state = dict(sorted(states.items()))
    _finish(report)


def _finish(report: ImportReport, today: dt.date | None = None) -> None:
    if report.rows_loaded == 0:
        report.warnings.append("No usable licensee rows were found.")
        return
    if report.rows_loaded < COMPLETE_LIST_ROWS:
        report.warnings.append(
            f"Only {report.rows_loaded:,} licensee{'' if report.rows_loaded == 1 else 's'}: "
            "this looks like a partial or single-state list, not the complete monthly list."
        )
    if report.rows_skipped:
        share = report.rows_skipped / max(1, report.rows_read)
        if share > 0.05:
            report.warnings.append(
                f"{report.rows_skipped:,} row{'' if report.rows_skipped == 1 else 's'} "
                f"({share:.0%}) could not be read. "
                "The file may be damaged or edited."
            )
    if report.list_month:
        today = today or dt.date.today()
        year, month = int(report.list_month[:4]), int(report.list_month[5:])
        age = (today.year - year) * 12 + (today.month - month)
        if age > 2:
            report.warnings.append(
                f"This is the {report.list_month} list, {age} months old. ATF posts a new one "
                "every month."
            )
        elif age < 0:
            report.warnings.append(
                f"The file name says {report.list_month}, which is in the future. "
                "Check the file name."
            )


def inspect(path: str | Path) -> ImportReport:
    """Read the whole file and report on it, without building anything."""
    report, rows = read(path)
    for _ in rows:
        pass
    return report


__all__ = [
    "COMPLETE_LIST_ROWS",
    "EXPECTED_COLUMNS",
    "REQUIRED_COLUMNS",
    "ImportReport",
    "ListFormatError",
    "Problem",
    "format_phone",
    "inspect",
    "list_code_from_name",
    "list_month",
    "read",
]
