"""number_check: every number in a text must match a value in a card, within formatting and rounding tolerance."""
import re

from core.llm.base import _card_numbers

_TOKEN = re.compile(r"(?<![\w.])-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])-?\d+(?:\.\d+)?")


def _decimals(tok: str) -> int:
    return len(tok.split(".")[1]) if "." in tok else 0


def _matches(n: float, d: int, k: float) -> bool:
    """n (written with d decimals) equals card value k: exactly (to a cent) or after rounding k to n's own precision.
    Sign is ignored for decreases written as 'down 8%' against a card value of -8."""
    for kk in (k, -k):
        if abs(n - kk) <= 0.005 + 1e-9 or abs(round(kk, d) - n) <= 1e-9:
            return True
    return False


def number_check(text: str, card, allow=()) -> tuple[bool, list[float]]:
    """(ok, unknown_numbers). $, % and thousands commas are ignored; 1,234.50 equals 1234.5; 12 matches a card value of 12.4
    (rounding to the card's precision); a decrease may be written without its minus sign. Dates and ids in the card count as numbers."""
    known = _card_numbers(card) + [float(a) for a in allow]
    bad = []
    for tok in _TOKEN.findall(text):
        n = float(tok.replace(",", ""))
        if not any(_matches(n, _decimals(tok), k) for k in known):
            bad.append(n)
    return (not bad), bad
