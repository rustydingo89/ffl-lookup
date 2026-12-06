"""Parse and match FFL license numbers.

A full FFL number has six dash-separated parts::

    R-DD-CCC-TT-EE-SSSSS
    1-57-017-01-7M-12345

R  = ATF region (1 digit)        DD = ATF district office (2 digits)
CCC = county code (3 digits)     TT = license type (2 digits)
EE = expiration code (digit+letter)   SSSSS = sequence number (5 digits)

Real numbers get typed many ways: with dashes, with spaces, without any
separator, with only the first few parts, or with ``XX`` / ``*`` for the parts
somebody does not know. ``parse_query`` turns all of those into a
``LicenseQuery`` that can be matched against a stored number or turned into a
SQL ``LIKE`` pattern.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# Width of each part, in order.
WIDTHS = (1, 2, 3, 2, 2, 5)
LICENSE_TYPES = {
    "01": "Dealer in firearms (other than destructive devices)",
    "02": "Pawnbroker in firearms (other than destructive devices)",
    "03": "Collector of curios and relics",
    "06": "Manufacturer of ammunition for firearms",
    "07": "Manufacturer of firearms (other than destructive devices)",
    "08": "Importer of firearms (other than destructive devices)",
    "09": "Dealer in destructive devices",
    "10": "Manufacturer of destructive devices",
    "11": "Importer of destructive devices",
}
# Types that can normally receive a transfer shipped to them.
TRANSFER_TYPES = ("01", "02", "07", "08", "09", "10", "11")

_WILD = re.compile(r"^[xX*?]+$")
_SEP = re.compile(r"[\s\-_./]+")
_VALID = re.compile(r"^[0-9A-Za-z*?\s\-_./]+$")


class LicenseError(ValueError):
    """The text cannot be a license number or a piece of one."""


@dataclass(frozen=True)
class LicenseQuery:
    """A parsed license search.

    ``parts`` holds one entry per leading part; ``None`` means "any". ``mode``
    is how the query is matched: ``prefix`` (leading parts), ``sequence`` (just
    the 5-digit sequence number) or ``contains`` (substring of the compact form).
    """

    mode: str
    parts: tuple
    text: str = ""

    @property
    def exact(self) -> bool:
        """True when every part is given in full (no wildcards, nothing cut short)."""
        return self.complete and None not in self.parts

    @property
    def complete(self) -> bool:
        """True when the query names all six parts, so the pattern needs no trailing ``%``."""
        return (
            self.mode == "prefix"
            and len(self.parts) == len(WIDTHS)
            and (self.parts[-1] is None or len(self.parts[-1]) == WIDTHS[-1])
        )

    def like_pattern(self) -> str:
        """SQL LIKE pattern against the stored ``license`` column (dashed form)."""
        if self.mode == "sequence":
            return f"%-{self.parts[0]}"
        if self.mode == "contains":
            return f"%{_escape_like(self.text)}%"
        pieces = []
        for part, width in zip(self.parts, WIDTHS):
            pieces.append(_escape_like(part) if part is not None else "_" * width)
        return "-".join(pieces) + ("" if self.complete else "%")

    def matches(self, license_number: str) -> bool:
        """Python-side match, used by tests and the in-memory fallback."""
        value = license_number.upper()
        if self.mode == "sequence":
            return value.endswith("-" + self.parts[0])
        if self.mode == "contains":
            return self.text in re.sub(r"[^0-9A-Z]", "", value)
        segs = value.split("-")
        if len(segs) != len(WIDTHS):
            return False
        last = len(self.parts) - 1
        return all(
            p is None or (s.startswith(p) if i == last else s == p)
            for i, (p, s) in enumerate(zip(self.parts, segs))
        )


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def format_license(regn: str, dist: str, cnty: str, ltype: str, expiry: str, seq: str) -> str:
    """Join the six ATF columns into the standard dashed number."""
    return "-".join(
        [
            regn.strip(),
            dist.strip().zfill(2),
            cnty.strip().zfill(3),
            ltype.strip().zfill(2),
            expiry.strip().upper(),
            seq.strip().zfill(5),
        ]
    )


def _is_wild(token: str) -> bool:
    return bool(_WILD.match(token))


def _check_part(token: str, index: int, partial_ok: bool = False) -> str | None:
    width = WIDTHS[index]
    if _is_wild(token):
        return None
    token = token.upper()
    if partial_ok and len(token) < width:
        # The last part may be cut short: "1-57-01" matches counties 010-019.
        ok = bool(re.fullmatch(r"[0-9]", token)) if index == 4 else token.isdigit()
        if not ok:
            raise LicenseError(f"Part {index + 1} ('{token}') should be digits." + _o_hint(token))
        return token
    if len(token) != width:
        raise LicenseError(
            f"Part {index + 1} should be {width} character{'s' if width > 1 else ''}, "
            f"got '{token}'. Use XX or * for a part you do not know."
        )
    if index == 4:
        if not re.fullmatch(r"[0-9][A-Z0-9]", token):
            raise LicenseError(f"Expiration code '{token}' should look like 7M.")
    elif not token.isdigit():
        raise LicenseError(f"Part {index + 1} ('{token}') should be digits." + _o_hint(token))
    return token


def _o_hint(token: str) -> str:
    return " (Is that a letter O instead of a zero?)" if "O" in token.upper() else ""


# Dashes people paste from documents and email: hyphen, en dash, em dash, minus, etc.
_DASHES = re.compile("[\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d]")
# "FFL# 1-57-...", "FFL No. 1-57-...", "License: 1-57-...", "Lic #1-57-..."
_PREFIX = re.compile(
    r"^\s*(?:(?:FFL|LICENSE|LIC)\s*(?:NO\.?|NUMBER|NUM|#)?|NO\.?|#)\s*[:#]?\s*", re.IGNORECASE
)


def normalize_input(raw: str | None) -> str:
    """Clean up what a person pasted: odd dashes, full-width characters, an ``FFL#`` label.

    The result still has to go through :func:`parse_query`; this only removes noise.
    """
    text = unicodedata.normalize("NFKC", raw or "")
    text = _DASHES.sub("-", text).strip()
    text = _PREFIX.sub("", text, count=1) if _PREFIX.match(text) else text
    return text.strip().strip(".,;:")


def parse_query(raw: str, contains: bool = False) -> LicenseQuery:
    """Turn what a person typed into a ``LicenseQuery``.

    Accepted forms::

        1-57-017-01-7M-12345   full number, dashes
        15701701 7M 12345      spaces or no separators (15 characters)
        1-57                   leading parts only (prefix match)
        1-57-01                the last part may be cut short too (county 010-019)
        1-57-XXX-01            unknown parts as X, XX, XXX or *
        12345                  5 digits alone: the sequence number
        X-XX-XXX-XX-XX-12345   wildcards everywhere except the sequence
        --contains 701         substring of the compact form
    """
    text = normalize_input(raw)
    if not text:
        raise LicenseError("Enter a license number.")
    if len(text) > 40 or not _VALID.match(text):
        raise LicenseError(
            "That does not look like a license number. An FFL number has six parts, like "
            "1-57-017-01-7M-12345."
        )

    if contains:
        compact = re.sub(r"[^0-9A-Za-z]", "", text).upper()
        if len(compact) < 3:
            raise LicenseError("Substring search needs at least 3 characters.")
        return LicenseQuery("contains", (), compact)

    tokens = [t for t in _SEP.split(text) if t != ""]
    if not tokens:
        raise LicenseError("Enter a license number.")

    if len(tokens) == 1 and not _is_wild(tokens[0]):
        compact = tokens[0].upper()
        if len(compact) == sum(WIDTHS) and "*" not in compact and "?" not in compact:
            # 15 characters with no separators: slice by width.
            tokens, pos = [], 0
            for width in WIDTHS:
                tokens.append(compact[pos : pos + width])
                pos += width
        elif re.fullmatch(r"\d{5}", compact):
            return LicenseQuery("sequence", (compact,), compact)
        else:
            # Compact prefix like "15701": slice greedily by width.
            if not re.fullmatch(r"[0-9A-Z]+", compact) or len(compact) > sum(WIDTHS):
                raise LicenseError(
                    "That does not look like a license number. An FFL number has six parts, "
                    "like 1-57-017-01-7M-12345."
                )
            if not compact[0].isdigit():
                raise LicenseError(
                    f"'{tokens[0]}' is not a license number: they start with a region digit, "
                    "like 1-57-017-01-7M-12345. To search by name, use a name search."
                )
            tokens, pos = [], 0
            for width in WIDTHS:
                if pos >= len(compact):
                    break
                tokens.append(compact[pos : pos + width])
                pos += width

    if len(tokens) > len(WIDTHS):
        raise LicenseError("A license number has six parts: R-DD-CCC-TT-EE-SSSSS.")

    parts = tuple(
        _check_part(tok, i, partial_ok=i == len(tokens) - 1) for i, tok in enumerate(tokens)
    )
    # Trailing wildcards add nothing to a prefix match.
    trimmed = list(parts)
    while trimmed and trimmed[-1] is None and len(trimmed) < len(WIDTHS):
        trimmed.pop()
    if not trimmed:
        raise LicenseError("Give at least one real part of the number.")
    return LicenseQuery("prefix", tuple(trimmed), text.upper())


# --------------------------------------------------------------------------- validation

PART_NAMES = (
    "region",
    "district",
    "county",
    "license_type",
    "expiration_code",
    "sequence",
)


@dataclass
class LicenseCheck:
    """The result of :func:`validate`: is this a well-formed, complete FFL number?

    ``valid`` means the format is right (six parts, right widths, a known license
    type). It does not mean the license exists or is current: look it up in the
    list for that.
    """

    input: str
    valid: bool
    normalized: str = ""
    parts: dict = field(default_factory=dict)
    license_type_name: str = ""
    transfer_capable: bool = False
    problems: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "input": self.input,
            "valid": self.valid,
            "normalized": self.normalized,
            "parts": self.parts,
            "license_type_name": self.license_type_name,
            "transfer_capable": self.transfer_capable,
            "problems": self.problems,
        }


def validate(raw: str | None) -> LicenseCheck:
    """Check that ``raw`` is one complete FFL number and return its parts.

    Accepts the same spellings as :func:`parse_query` (dashes, spaces, no
    separators, odd dashes, an ``FFL#`` label) but no wildcards and nothing cut
    short.
    """
    text = (raw or "").strip()
    try:
        q = parse_query(text)
    except LicenseError as exc:
        return LicenseCheck(text, False, problems=[str(exc)])
    if q.mode == "sequence":
        return LicenseCheck(
            text,
            False,
            problems=["That is only the 5-digit sequence number. A full number has six parts."],
        )
    if not q.exact:
        missing = len(WIDTHS) - len([p for p in q.parts if p is not None])
        return LicenseCheck(
            text,
            False,
            problems=[
                f"That is a partial number ({missing} part{'s' if missing != 1 else ''} missing "
                "or wildcarded). A full number looks like 1-57-017-01-7M-12345."
            ],
        )
    parts = dict(zip(PART_NAMES, q.parts))
    number = "-".join(q.parts)
    problems = []
    if parts["region"] == "0":
        problems.append("Region 0 does not exist; ATF regions are 1 to 9.")
    ltype = parts["license_type"]
    if ltype not in LICENSE_TYPES:
        problems.append(f"License type {ltype} is not a known FFL type (01-03, 06-11).")
    return LicenseCheck(
        text,
        not problems,
        number,
        parts,
        LICENSE_TYPES.get(ltype, ""),
        ltype in TRANSFER_TYPES,
        problems,
    )
