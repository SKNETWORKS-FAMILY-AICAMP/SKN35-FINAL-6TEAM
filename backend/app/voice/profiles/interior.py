"""인테리어(IKEA 시연 카탈로그) 음성 프로필. 가구 상담이 씁니다. 엔진은 PC 와 같고 사전과 카탈로그만 다릅니다.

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
from app.voice.normalize import Alias, Lexicon, parse_sino
from app.voice.profile import VoiceProfile

VERSION = "interior-2026-12-27"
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

# 시리즈 이름처럼 들리지만 따로 쓰는 말입니다. "빌리고 싶어요", "빌라에 살아요", "다크 그레이", "박스 하나"는 그대로 둡니다.
# 둘째 칸의 가구가 바로 뒤에 오면 잘못 받아쓴 이름으로 보고 되묻습니다("박스 옷장" 이면 PAX).
_OTHER_WORDS = (
    (r"박스|팩스(?=로|\s?번호)", "옷장"),
    ("빌려|빌린|빌릴|빌라|밀리|불리|벌리|실리|질리", "책장"),
    ("다크|마크|아크", "테이블|선반"),
    ("베스트", "TV|티비|티브이|거실장|수납장"),
    ("말씀", "침대|서랍장"),
    ("미세", "책상"),
    ("스타|쉬다", "수납"),
)
KEEP = re.compile(
    # 이름과 글자까지 같아 뒤에 오는 말로만 가를 수 있는 것
    r"빌리(?:고|면|는\s?(?:거|건|걸|것|게|데|서비스|비용|방법|기간))"
    r"|사이\s?공간" + "".join(rf"|(?:{words})(?!\s?(?:{items}))" for words, items in _OTHER_WORDS)
)

# 말로 한 길이("3m 20", "3m 이십", "3m 20cm"). 화면은 한 수로 적힌 치수를 읽으므로 "3.2m" 로 적습니다. 값은 같습니다.
# cm 를 말하지 않았으면 뒤에 길이 이야기가 이어질 때만 바꿉니다("3m 20개" 는 그대로).
_SPOKEN_LENGTH = re.compile(
    r"(?<![\d.])(\d{1,2})m\s?"
    r"(?:([1-9]\d)cm|(?:([1-9]\d)|([이삼사오육칠팔구]?십(?:[일삼사오육칠팔구]|이(?!요|에요|고|랑|면|나|지))?))"
    r"(?=\s?(?:$|[,.]|에|은|는|이|로|요|정도|쯤|짜리|곱하기|[x×]|까지|부터|보다|만큼|떨어|띄|넘|가로|세로|폭|높이|길이|방|벽)))"
)


def _length(match: re.Match[str]) -> str:
    meters, with_cm, digits, spoken = match.groups()
    rest = with_cm or digits
    cm = int(rest) if rest else parse_sino(spoken, 0)[0]
    return f"{int(meters) + cm / 100:.2f}".rstrip("0") + "m"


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
    return Lexicon(
        domain="interior",
        version=VERSION,
        aliases=aliases(),
        units=(*UNITS, ("밀리", "mm")),
        canonical_rules=((_SPOKEN_LENGTH, _length),),
        keep=KEEP,
    )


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
            f"가구·수납 상담입니다. 시리즈 이름은 {', '.join(spoken for _, spoken in SERIES)}입니다."
            " 치수는 가로 120cm, 3.2m처럼 적습니다."
        ),
        correction_terms=lambda: ", ".join(f"{s}({n})" for n, s in SERIES),
    )
