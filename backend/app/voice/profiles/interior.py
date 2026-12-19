"""인테리어(IKEA 시연 카탈로그) 음성 프로필. 실험용입니다. 엔진 파일은 그대로 두고 사전과 카탈로그만 바꿔 붙입니다.

시리즈 이름은 이케아 한국어 표기 하나씩만 둡니다. 받침·모음 하나가 다른 말("팩스")은 바꾸지 않고 확인 후보로만 냅니다.
"""

from __future__ import annotations

import re
import threading
import time
from collections import Counter
from contextlib import closing

from app.contracts.voice import ReadingEntry
from app.voice.linking import CatalogIndex, Family, Span
from app.voice.normalize import Alias, Lexicon
from app.voice.profile import VoiceProfile

VERSION = "interior-2026-12-01"
DEMO_COMPANY_ID = 2026113001

SERIES: tuple[tuple[str, str], ...] = (
    ("PAX", "팍스"),
    ("METOD", "메토드"),
    ("BESTÅ", "베스토"),
    ("TROFAST", "트로파스트"),
    ("KALLAX", "칼락스"),
    ("BILLY", "빌리"),
    ("EKET", "에케트"),
    ("KOMPLEMENT", "콤플리멘트"),
    ("ENHET", "엔헤트"),
    ("TONSTAD", "톤스타드"),
    ("IVAR", "이바르"),
    ("SMÅSTAD", "스모스타드"),
    ("HAVSTA", "하브스타"),
    ("PLATSA", "플랏사"),
    ("VIHALS", "비할스"),
    ("BOAXEL", "보악셀"),
    ("BRIMNES", "브림네스"),
    ("NORDLI", "노르들리"),
    ("HEMNES", "헴네스"),
    ("SKYTTA", "쉬타"),
    ("ELVARLI", "엘바를리"),
    ("IDANÄS", "이다네스"),
    ("ALEX", "알렉스"),
    ("TROTTEN", "트로텐"),
    ("JONAXEL", "요낙셀"),
    ("LISABO", "리사보"),
    ("LACK", "라크"),
    ("MICKE", "미케"),
    ("HYLLIS", "휠리스"),
    ("IDÅSEN", "이도센"),
    ("MALM", "말름"),
    ("OMAR", "오마르"),
    ("STUK", "스투크"),
    ("VIMLE", "빔레"),
    ("KIVIK", "키비크"),
    ("BEKANT", "베칸트"),
    ("NORDEN", "노르덴"),
    ("POÄNG", "포엥"),
    ("SÖDERHAMN", "쇠데르함"),
    ("STRANDMON", "스트란드몬"),
    ("SANDSBERG", "산드스베리"),
)
UNITS = (("제곱미터", "㎡"), ("미터", "m"), ("평", "평"))

_L = r"(?<![A-Za-zÀ-ÿ0-9])"
_R = r"(?![A-Za-zÀ-ÿ0-9])"
_SERIES_RE = re.compile(
    _L
    + "("
    + "|".join(re.escape(n) for n, _ in sorted(SERIES, key=lambda s: -len(s[0])))
    + ")"
    + _R,
    re.I,
)


def aliases() -> tuple[Alias, ...]:
    return tuple(Alias(spoken, name, "series", fuzzy=True) for name, spoken in SERIES)


def extract(text: str) -> list[Span]:
    spans = []
    for match in _SERIES_RE.finditer(text):
        key = match.group(1).upper()
        spans.append(
            Span(match.start(), match.end(), match.group(), "series", key, key, has_prefix=True)
        )
    return spans


def build_index(names: list[str], company_id: int) -> CatalogIndex:
    counts = Counter(name.split(" ")[0].upper() for name in names if name)
    known = {n.upper(): n for n, _ in SERIES}
    families = [
        Family(
            "series", known.get(series, series), known.get(series, series), series, series, count=n
        )
        for series, n in counts.items()
    ]
    return CatalogIndex(families, company_id=company_id)


_cache: dict[int, tuple[float, CatalogIndex]] = {}
_lock = threading.Lock()


def catalog(company_id: int) -> CatalogIndex:
    now = time.monotonic()
    with _lock:
        cached = _cache.get(company_id)
        if cached and cached[0] > now:
            return cached[1]
        try:
            from app.db.connection import get_connection

            with closing(get_connection()) as connection, connection.cursor() as cursor:
                cursor.execute(
                    "SELECT name FROM buildwise_interior.catalog_items WHERE company_id=%s",
                    (company_id,),
                )
                names = [row[0] for row in cursor.fetchall()]
            index = (
                build_index(names, company_id)
                if names
                else CatalogIndex((), status="no_catalog", company_id=company_id)
            )
            _cache[company_id] = (now + 600, index)
        except Exception:
            index = CatalogIndex.unavailable(company_id)
            _cache[company_id] = (now + 30, index)
        return index


def lexicon(index: CatalogIndex) -> Lexicon:
    return Lexicon(domain="interior", version=VERSION, aliases=aliases(), units=UNITS)


def reading() -> list[ReadingEntry]:
    names = [ReadingEntry(text=name, spoken=spoken) for name, spoken in SERIES]
    units = [ReadingEntry(text=text, spoken=spoken, unit=True) for spoken, text in UNITS]
    return [*names, *units]


def profile() -> VoiceProfile:
    return VoiceProfile(
        domain="interior",
        version=VERSION,
        catalog=catalog,
        lexicon=lexicon,
        extract=extract,
        reading=reading,
        transcription_hint=lambda: (
            "가구·수납 상담입니다. 표기 예: KALLAX 선반, PAX 옷장, BESTÅ TV장, 가로 120cm."
        ),
        correction_terms=lambda: ", ".join(f"{s}({n})" for n, s in SERIES),
    )
