"""Mask contact and identity numbers before a customer's words are stored.

Korean particles attach directly to numbers ("010-1234-5678로"), and `\\b` treats Hangul as a word
character, so the patterns use digit boundaries instead.
"""

import re
from typing import Any

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_RRN = re.compile(r"(?<!\d)\d{6}\s*-\s*[1-8]\d{6}(?!\d)")
_MOBILE = re.compile(r"(?<![\d+])(?:\+\s?82[\s.-]?0?|0)1[016789][\s.-]?\d{3,4}[\s.-]?\d{4}(?!\d)")
_LANDLINE = re.compile(
    r"(?<![\d+])(?:\+\s?82[\s.-]?0?|0)(?:2|[3-6]\d)[\s.-]?\d{3,4}[\s.-]?\d{4}(?!\d)"
)
_CARD = re.compile(r"(?<!\d)\d{4}([\s-]?)\d{4}\1\d{4}\1\d{4}(?!\d)")


def _luhn(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def _card(match: re.Match) -> str:
    digits = re.sub(r"\D", "", match.group(0))
    # Card issuers start with 2-6 or 9 (domestic) and the number passes the checksum.
    # A resolution list such as "1920 1080 2560 1440" stays as written.
    return "[카드번호]" if digits[0] in "234569" and _luhn(digits) else match.group(0)


def mask(text: str) -> str:
    text = _EMAIL.sub("[이메일]", text)
    text = _RRN.sub("[주민등록번호]", text)
    text = _CARD.sub(_card, text)
    text = _MOBILE.sub("[전화번호]", text)
    text = _LANDLINE.sub("[전화번호]", text)
    return text


def mask_tree(value: Any) -> Any:
    """Redact strings in a JSON value without changing its numeric values or field names."""
    if isinstance(value, str):
        return mask(value)
    if isinstance(value, list):
        return [mask_tree(item) for item in value]
    if isinstance(value, dict):
        return {key: mask_tree(item) for key, item in value.items()}
    return value
