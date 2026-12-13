"""Does every number in an answer come from somewhere? (pure text in, findings out)

A language model writes plausible text, and a plausible wrong number is the worst thing a finance
assistant can produce. So the answer is compared with its evidence (tool results, cited passages
and the user's question): each number must appear there, allowing for rounding and for lakh/crore.

What this proves: no number was invented or calculated by the model. What it does not prove: that
the right number is next to the right word ("cash is ₹50,000" when that is the profit). That is why
the page shows the tool results under every answer.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

Unit = Literal["percent", "money", "plain"]
SCALES = {"lakh": 10**5, "lakhs": 10**5, "crore": 10**7, "crores": 10**7, "cr": 10**7}
# Ordinary wording rather than claims: "one of the 3 methods", "100%" of the money.
HARMLESS = {(Decimal(n), "plain") for n in (0, 1, 2, 3)} | {(Decimal(100), "percent")}

_MONTHS = {
    name: number
    for number, full in enumerate(
        [
            "january",
            "february",
            "march",
            "april",
            "may",
            "june",
            "july",
            "august",
            "september",
            "october",
            "november",
            "december",
        ],
        start=1,
    )
    for name in (full, full[:3], full[:4])  # "sept"
}
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DMY = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH})\.?,?\s+(\d{{4}})\b", re.I)
_MDY = re.compile(rf"\b({_MONTH})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I)
_CITATION = re.compile(r"\[(\d{1,2}(?:\s*,\s*\d{1,2})*)\]")
_LIST_MARKER = re.compile(r"^\s*\d{1,2}[.)]\s+", re.M)
_MINUS = "-\u2212"  # the keyboard hyphen and the typographic minus
_BULLET = re.compile(rf"^\s*[{_MINUS}*]\s+", re.M)
_NUMBER = re.compile(
    # A sign touches its number and follows a space: "10-15%" is a range, not minus 15.
    rf"(?:(?<![\w%])(?P<sign>[{_MINUS}+]))?"
    rf"(?:(?P<money>₹|\bRs\.?|\bINR)\s?(?P<inner>[{_MINUS}])?)?"
    r"(?<![\w.])(?P<digits>\d[\d,]*(?:\.\d+)?)"
    r"(?:\s?(?P<percent>%|per\s?cent\b|percentage\s+points?\b)"
    r"|\s?(?P<scale>lakhs?|crores?|cr)\b)?",
    re.I,
)


@dataclass(frozen=True)
class Number:
    text: str
    value: Decimal  # without sign or scale
    unit: Unit
    negative: bool
    scale: int
    step: Decimal  # the smallest digit written: 0.1 for "15.3"


@dataclass(frozen=True)
class Check:
    ok: bool
    checked: int  # how many numbers were looked up
    unsupported: list[str]  # numbers and dates without a source
    bad_citations: list[int]
    cited: list[int]


def _dates(text: str) -> tuple[str, set[date], list[tuple[str, date | None]]]:
    """Take the dates out of the text, so that "11" in "11 December" is not a number."""
    found: list[tuple[str, date | None]] = []

    def take(match: re.Match[str], y: str, m: int, d: str) -> str:
        try:
            found.append((match.group(), date(int(y), m, int(d))))
        except ValueError:
            found.append((match.group(), None))
        return " "

    text = _ISO.sub(lambda m: take(m, m[1], int(m[2]), m[3]), text)
    text = _DMY.sub(lambda m: take(m, m[3], _MONTHS[m[2].lower()], m[1]), text)
    text = _MDY.sub(lambda m: take(m, m[3], _MONTHS[m[1].lower()], m[2]), text)
    return text, {d for _, d in found if d}, found


def numbers(text: str) -> list[Number]:
    text = re.sub(r"\b(NIFTY|SENSEX)\s?\d+", " ", text, flags=re.I)  # names, not amounts
    out = []
    for m in _NUMBER.finditer(text):
        digits = m["digits"].replace(",", "")
        decimals = len(digits.partition(".")[2])
        unit: Unit = "percent" if m["percent"] else "money" if m["money"] else "plain"
        out.append(
            Number(
                text=m.group().strip(),
                value=Decimal(digits),
                unit=unit,
                negative=bool(m["inner"]) or m["sign"] not in (None, "+"),
                scale=SCALES.get((m["scale"] or "").lower(), 1),
                step=Decimal(1).scaleb(-decimals),
            )
        )
    return out


def _supports(source: Number, claim: Number) -> bool:
    """Could `claim` be `source` copied or rounded?"""
    if claim.unit == "percent" and source.unit != "percent":
        return False
    if claim.unit == "money" and source.unit == "percent":
        return False
    if claim.negative and not source.negative:
        return False
    gap = abs(source.value * source.scale - claim.value * claim.scale)
    if (claim.scale == 1 and claim.step > source.step) or claim.scale > 1:
        return gap <= claim.step * claim.scale / 2
    return gap == 0


def citations(text: str) -> list[int]:
    found = [int(n) for m in _CITATION.finditer(text) for n in m[1].split(",")]
    return list(dict.fromkeys(found))


def check(answer: str, evidence: Iterable[str], passages: int) -> Check:
    """`passages`: how many numbered passages the answer may cite as [1], [2], ..."""
    cited = citations(answer)
    text = _BULLET.sub("", _LIST_MARKER.sub("", _CITATION.sub(" ", answer)))
    text, _, claimed_dates = _dates(text)

    source_numbers: list[Number] = []
    source_dates: set[date] = set()
    for piece in evidence:
        rest, dates, _ = _dates(piece)
        source_dates |= dates
        source_numbers += numbers(rest)
    years = {Decimal(d.year) for d in source_dates}

    unsupported = [raw for raw, day in claimed_dates if day not in source_dates]
    claims = numbers(text)
    for claim in claims:
        if (claim.value, claim.unit) in HARMLESS and claim.scale == 1:
            continue
        if claim.unit == "plain" and claim.value in years:
            continue
        if not any(_supports(s, claim) for s in source_numbers):
            unsupported.append(claim.text)
    bad = [n for n in cited if not 1 <= n <= passages]
    return Check(
        ok=not unsupported and not bad,
        checked=len(claims) + len(claimed_dates),
        unsupported=list(dict.fromkeys(unsupported)),
        bad_citations=bad,
        cited=[n for n in cited if n not in bad],
    )
