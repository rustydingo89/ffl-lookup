"""Typo-tolerant word matching for name and city search (stdlib only).

At build time every word of a licensee's name, business name and city goes into
a ``words`` table, and each distinct word's character trigrams go into a
``grams`` table. At search time each query word is matched three ways, best
first: the exact word, a word that starts with it, then a word within one or two
typos (found through shared trigrams, confirmed by edit distance). A dealer's
score is the sum of its best match for each query word, so "pretend armry
mockford" still puts Pretend Armory in Mockford on top.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata

# Words that say nothing about which dealer you mean.
STOPWORDS = frozenset(
    "LLC INC CO CORP CORPORATION COMPANY THE AND OF DBA LTD LP LLP PLLC PC".split()  # noqa: SIM905
)
EXACT, PREFIX, TYPO1, TYPO2 = 1.0, 0.85, 0.7, 0.5
MAX_CANDIDATE_WORDS = 300
_SPLIT = re.compile(r"[^0-9A-Z]+")


def normalize(text: str | None) -> str:
    """Upper case, accents removed, ``&`` spelled out, apostrophes dropped."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text.upper().replace("&", " AND ").replace("'", "").replace("\u2019", "")


def words(text: str | None) -> list:
    """Searchable words: letters and digits, stop words and one-letter words dropped."""
    return [w for w in _SPLIT.split(normalize(text)) if len(w) > 1 and w not in STOPWORDS]


def trigrams(word: str) -> set:
    padded = f"^{word}$"
    return {padded[i : i + 3] for i in range(len(padded) - 2)}


def edit_distance(a: str, b: str, limit: int = 2) -> int:
    """Optimal-string-alignment distance (a swap of two letters counts as one), capped.

    Returns ``limit + 1`` as soon as the distance must exceed ``limit``.
    """
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2 = None
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if (
                prev2 is not None
                and i > 1
                and j > 1
                and a[i - 1] == b[j - 2]
                and a[i - 2] == b[j - 1]
            ):
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


def allowed_typos(word: str) -> int:
    """Short words must match closely; longer words may have more slips."""
    if len(word) <= 3:
        return 0
    if len(word) <= 6:
        return 1
    return 2


def match_word(con: sqlite3.Connection, word: str) -> dict:
    """``{indexed word: weight}`` for one query word."""
    found = (
        {word: EXACT}
        if con.execute("SELECT 1 FROM words WHERE word = ? LIMIT 1", (word,)).fetchone()
        else {}
    )
    if len(word) >= 3:
        # Prefix: "ARM" finds ARMS, ARMORY. A range scan uses the index.
        for (w,) in con.execute(
            "SELECT DISTINCT word FROM words WHERE word > ? AND word < ? LIMIT ?",
            (word, word + "\uffff", MAX_CANDIDATE_WORDS),
        ):
            found.setdefault(w, PREFIX)
    typos = allowed_typos(word)
    if typos:
        grams = sorted(trigrams(word))
        marks = ",".join("?" * len(grams))
        need = max(1, len(grams) - 3 * typos)
        rows = con.execute(
            f"SELECT word, COUNT(*) AS n FROM grams WHERE gram IN ({marks}) "  # noqa: S608
            "GROUP BY word HAVING n >= ? ORDER BY n DESC LIMIT ?",
            (*grams, need, MAX_CANDIDATE_WORDS),
        ).fetchall()
        for w, _ in rows:
            if w in found:
                continue
            d = edit_distance(word, w, typos)
            if d <= typos:
                found[w] = TYPO1 if d <= 1 else TYPO2
    return found


def score_dealers(con: sqlite3.Connection, query_words: list) -> dict:
    """``{dealer_id: (words matched, score)}`` for dealers matching any query word."""
    scores = {}
    for qw in query_words:
        best = {}
        matches = match_word(con, qw)
        if not matches:
            continue
        items = list(matches.items())
        for i in range(0, len(items), 500):
            chunk = dict(items[i : i + 500])
            marks = ",".join("?" * len(chunk))
            for dealer_id, w in con.execute(
                f"SELECT dealer_id, word FROM words WHERE word IN ({marks})",  # noqa: S608
                list(chunk),
            ):
                weight = chunk[w]
                if weight > best.get(dealer_id, 0):
                    best[dealer_id] = weight
        for dealer_id, weight in best.items():
            n, total = scores.get(dealer_id, (0, 0.0))
            scores[dealer_id] = (n + 1, total + weight)
    return scores
