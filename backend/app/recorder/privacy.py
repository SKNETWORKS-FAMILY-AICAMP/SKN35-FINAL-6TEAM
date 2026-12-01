"""Mask contact and identity numbers before a customer's words are stored."""

import re

_PATTERNS = (
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[이메일]"),
    (re.compile(r"\b\d{6}\s*-\s*[1-8]\d{6}\b"), "[주민등록번호]"),
    (re.compile(r"\b(?:\d{4}[\s-]?){3}\d{4}\b"), "[카드번호]"),
    (re.compile(r"\b0\d{1,2}[\s.-]?\d{3,4}[\s.-]?\d{4}\b"), "[전화번호]"),
)


def mask(text: str) -> str:
    for pattern, label in _PATTERNS:
        text = pattern.sub(label, text)
    return text
