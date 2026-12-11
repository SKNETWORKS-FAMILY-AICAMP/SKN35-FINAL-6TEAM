"""PC 부품 음성 사전: 받아쓴 부품 이름을 표준 표기로 바꾸고, 매장 카탈로그의 상품군에 잇는 데 씁니다.

별칭은 읽기 사전(reading.py)을 뒤집어 만들고, 숫자 읽기 변형(파이브·오·5)은 규칙으로 만듭니다.
상품군 색인은 공용 DB 의 parts 를 읽기만 해서 만들고 10분 동안 둡니다. DB 가 바뀌면 다음 색인에 따라옵니다.
"""

from __future__ import annotations

import re
import threading
import time
from collections import Counter
from collections.abc import Callable
from contextlib import closing
from functools import cache

from app.voice.linking import CatalogIndex, Family, Span
from app.voice.normalize import Alias, Lexicon

from .reading import _READINGS

VERSION = "hardware-2026-12-02"

_ENGLISH = {"3": "쓰리", "5": "파이브", "7": "세븐", "9": "나인", "4": "포", "6": "식스"}
_SINO = {"3": "삼", "5": "오", "7": "칠", "9": "구", "4": "사", "6": "육"}

# 읽기 사전 가운데 받아쓴 글에서 바꾸지 않는 것: 흔한 우리말이거나 바꿀 필요가 없는 외래어.
_KEEP = {
    "Core",
    "PSU",
    "RAM",
    "Gold",
    "Bronze",
    "Platinum",
    "Titanium",
    "80 PLUS",
    "AIO",
    "OLED",
    "Bluetooth",
    "Wi-Fi",
    "DisplayPort",
    "Intel",
    "CPU",
    "GPU",
}
_PREFIXES = {"RTX", "GTX", "RX", "Arc", "GeForce", "Radeon", "Ryzen", "Threadripper", "Core Ultra"}
_SUFFIXES = {"Ti", "SUPER", "XTX", "XT", "X3D"}


def _digit_variants(spoken: str, canonical: str) -> list[tuple[str, str]]:
    """끝이 영어 숫자인 읽기("라이젠 세븐")에 한자어 숫자·아라비아 숫자 변형을 더합니다."""
    variants = [(spoken, canonical)]
    for digit, english in _ENGLISH.items():
        if spoken.endswith(english):
            stem = spoken[: -len(english)]
            variants += [(stem + _SINO[digit], canonical), (stem + digit, canonical)]
    return variants


@cache
def aliases() -> tuple[Alias, ...]:
    items: list[Alias] = []
    for text, spoken, _prefix in _READINGS:
        if text in _KEEP or spoken == text:
            continue
        if (
            text.startswith(("Ryzen ", "Core Ultra "))
            or re.fullmatch(r"i[3579]", text)
            or text in _PREFIXES
        ):
            role = "prefix"
        elif text in _SUFFIXES:
            role = "suffix"
        else:
            role = "term"
        for variant, canonical in _digit_variants(spoken, text):
            items.append(Alias(variant, canonical, role))
    # i3~i9 는 "아이 5" 처럼 숫자로도 받아씁니다(개발 세트).
    items += [Alias(f"아이 {n}", f"i{n}", "prefix") for n in "3579"]
    # 모델 번호 뒤 접미사(CPU). 수 바로 뒤에서만 바꿉니다.
    items += [
        Alias("엑스 3D", "X3D", "suffix"),
        Alias("케이에프", "KF", "suffix"),
        Alias("케이에스", "KS", "suffix"),
        Alias("케이", "K", "suffix"),
        Alias("에프", "F", "suffix"),
        Alias("엑스", "X", "suffix"),
        Alias("지", "G", "suffix"),
    ]
    # Arc 모델 번호 앞 글자(A750, B580). 접두어와 수 사이에서만 바꿉니다.
    items += [Alias("에이", "A", "letter"), Alias("비", "B", "letter")]
    # 개발 세트에서 본 받아쓰기 표기.
    items += [Alias("엔비엠이", "NVMe"), Alias("엘엘엠", "LLM")]
    return tuple(items)


# 상담에서 자주 나오고, 소리가 비슷해 자모 하나가 다르게 적히는 낱말("보성능", "플로드").
# 자모 하나 차이인 실제 우리말이 많은 말(케이스·메모리·프리미어)은 넣지 않습니다.
NEAR_WORDS: tuple[str, ...] = (
    *("고성능", "저전력", "가성비", "게이밍", "게임용", "사무용", "해상도", "주사율"),
    *("렌더링", "딥러닝", "인공지능", "클로드", "디퓨전", "포토샵", "언리얼", "블렌더"),
    *("배틀그라운드", "배틀필드", "발로란트", "오버워치", "로스트아크", "마인크래프트"),
    *("스파이더맨", "어쌔신크리드"),
    *("컴퓨터", "모니터", "메인보드", "그래픽카드", "저장장치", "업그레이드"),
    *("지포스", "라데온", "라이젠", "엔비디아", "스레드리퍼", "코어 울트라", "엔브이엠이"),
)
NEAR_KEEP = frozenset(
    ("구성비", "네이밍", "게이팅", "벤더링", "대상도", "블렌드", "컴퓨트", "클로즈")
)

_L = r"(?<![A-Za-z0-9])"
_R = r"(?![A-Za-z0-9])"


def _upper_join(match: re.Match[str]) -> str:
    return match.group(1).upper() + " " + match.group(2)


CANONICAL_RULES: tuple[tuple[re.Pattern[str], str | Callable[[re.Match[str]], str]], ...] = (
    (re.compile(_L + r"(rtx|gtx|rx)\s*(\d)", re.I), _upper_join),
    (re.compile(r"(RTX|GTX|RX) (\d{2}) (\d{2})(?!\d)"), r"\1 \2\3"),
    (
        re.compile(_L + r"arc\s*([ab])\s*(\d{3})" + _R, re.I),
        lambda m: f"Arc {m.group(1).upper()}{m.group(2)}",
    ),
    (re.compile(r"(\d)\s*ti\s*super" + _R, re.I), r"\1 Ti SUPER"),
    (re.compile(r"(\d)\s*ti" + _R, re.I), r"\1 Ti"),
    (re.compile(r"(\d)\s*super" + _R, re.I), r"\1 SUPER"),
    (re.compile(r"(\d)\s*xt\s*x" + _R, re.I), r"\1 XTX"),
    (re.compile(r"(\d)\s*xtx" + _R, re.I), r"\1 XTX"),
    (re.compile(r"(\d)\s*xt" + _R, re.I), r"\1 XT"),
    (re.compile(_L + r"i\s*([3579])\s*-?\s*(\d{4,5})", re.I), r"i\1-\2"),
    (re.compile(r"(\d)\s*x3d" + _R, re.I), r"\1X3D"),
    (re.compile(r"(\d{4,5})\s*(kf|ks|k|f)" + _R, re.I), lambda m: m.group(1) + m.group(2).upper()),
    (re.compile(r"(\d{4})\s*x" + _R, re.I), r"\1X"),
    (
        re.compile(r"(Ultra [579] \d{3})\s*(kf|k|f)" + _R, re.I),
        lambda m: m.group(1) + m.group(2).upper(),
    ),
    (re.compile(_L + r"ryzen\s*([3579])" + _R, re.I), r"Ryzen \1"),
    (re.compile(_L + r"ddr\s*([45])" + _R, re.I), r"DDR\1"),
    (re.compile(_L + r"nvme" + _R, re.I), "NVMe"),
    (re.compile(_L + r"m\.2" + _R, re.I), "M.2"),
    (re.compile(_L + r"pcie" + _R, re.I), "PCIe"),
    (re.compile(r"미니 ?(itx)" + _R, re.I), "Mini-ITX"),
)


# ── 상품 언급 찾기 ────────────────────────────────────────────────
_GPU_SUFFIX = r"(?:\s?Ti\s?SUPER|\s?Ti|\s?SUPER|\s?XTX|\s?XT|\s?GRE)"
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "gpu",
        re.compile(
            _L
            + r"(?:(?:GeForce|Radeon)\s*)?(?P<pre>RTX|GTX|RX)\s*(?P<num>\d{3,4})(?P<suf>"
            + _GPU_SUFFIX
            + r")?"
            + _R,
            re.I,
        ),
    ),
    # 두 자리만 들린 번호("B58")도 잡아 가까운 후보(B580)로 확인을 묻습니다.
    ("arc", re.compile(_L + r"Arc\s*(?P<letter>[AB])\s*(?P<num>\d{2,3})" + _R, re.I)),
    (
        "ryzen",
        re.compile(
            _L + r"Ryzen\s*(?P<tier>[3579])\s*(?P<num>\d{4})(?P<suf>X3D|XT|X|GT|G|F)?" + _R, re.I
        ),
    ),
    (
        "intel",
        re.compile(
            _L + r"(?:Core\s*)?i(?P<tier>[3579])-?(?P<num>\d{4,5})(?P<suf>KF|KS|K|F|T)?" + _R, re.I
        ),
    ),
    (
        "ultra",
        re.compile(
            _L + r"(?:Core\s*)?Ultra\s*(?P<tier>[579])\s*(?P<num>\d{3})(?P<suf>KF|K|F)?" + _R, re.I
        ),
    ),
    (
        "branded",
        re.compile(
            _L + r"(?:GeForce|Radeon)\s*(?P<num>\d{4})(?P<suf>" + _GPU_SUFFIX + r")?" + _R, re.I
        ),
    ),
    (
        "bare",
        re.compile(
            _L + r"(?P<num>\d{4,5})(?P<suf>X3D|" + _GPU_SUFFIX + r"|KF|KS|K|X|F)?" + _R, re.I
        ),
    ),
    (
        "incomplete",
        re.compile(
            _L
            + r"(?P<pre>RTX|GTX|RX|Ryzen\s?[3579]?|i[3579]|GeForce|Radeon)\s+(?P<word>[가-힣]{2,})"
            + r"(?P<tail>\s(?:티아이|슈퍼|엑스티엑스|엑스티|Ti|SUPER|XTX|XT)(?=[^A-Za-z0-9]|$))?",
            re.I,
        ),
    ),
)
_CPU_ONLY = {"X3D", "X", "K", "KF", "KS", "F"}
_GPU_ONLY = {"TI", "SUPER", "TISUPER", "XTX", "GRE"}
_NOT_MODEL_AFTER = re.compile(
    r"\s?(?:원|만|억|년|개|대|명|번|일|주|시간|분|초|살|위|점|퍼센트|%|평|배|p|P|피|W|GB|TB|Hz|mm|cm)"
)
_DIGIT_SYLLABLES = set("공영일이삼사오육칠팔구십백천")


def _suffix_key(raw: str | None) -> str:
    return "".join((raw or "").split()).upper()


def extract(text: str) -> list[Span]:
    taken: list[tuple[int, int]] = []
    spans: list[Span] = []

    def free(start: int, end: int) -> bool:
        return all(end <= s or start >= e for s, e in taken)

    for name, pattern in _PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.span()
            if not free(start, end):
                continue
            g = match.groupdict()
            num = g.get("num") or ""
            suf = _suffix_key(g.get("suf"))
            if name == "gpu":
                group = g["pre"].upper()
                span = Span(
                    start,
                    end,
                    match.group(),
                    "gpu",
                    group + num + suf,
                    num + suf,
                    group,
                    num,
                    suf,
                    has_prefix=True,
                )
            elif name == "arc":
                letter = g["letter"].upper()
                span = Span(
                    start,
                    end,
                    match.group(),
                    "gpu",
                    "ARC" + letter + num,
                    letter + num,
                    "ARC" + letter,
                    num,
                    "",
                    has_prefix=True,
                )
            elif name in ("ryzen", "intel", "ultra"):
                group = {"ryzen": "RYZEN", "intel": "INTEL", "ultra": "ULTRA"}[name]
                head = {"ryzen": "RYZEN", "intel": "I", "ultra": "ULTRA"}[name]
                span = Span(
                    start,
                    end,
                    match.group(),
                    "cpu",
                    head + g["tier"] + num + suf,
                    num + suf,
                    group,
                    num,
                    suf,
                    has_prefix=True,
                )
            elif name == "branded":
                span = Span(start, end, match.group(), "gpu", num + suf, num + suf, "", num, suf)
            elif name == "bare":
                if _NOT_MODEL_AFTER.match(text, end):
                    continue
                kind = "cpu" if suf in _CPU_ONLY else "gpu" if suf in _GPU_ONLY else None
                span = Span(start, end, match.group(), kind, num + suf, num + suf, "", num, suf)
            else:
                word = g["word"]
                share = sum(c in _DIGIT_SYLLABLES for c in word) / len(word)
                if share < 0.6:
                    continue
                pre = g["pre"].upper()
                kind = "cpu" if pre.startswith(("RYZEN", "I")) else "gpu"
                span = Span(start, end, match.group(), kind, "", "", incomplete=True)
            taken.append((start, end))
            spans.append(span)
    return sorted(spans, key=lambda s: s.start)


# ── 카탈로그 색인 ─────────────────────────────────────────────────
_GPU_NAME = re.compile(
    r"^(?P<pre>RTX|GTX|RX)\s+(?P<num>\d{3,4})(?:\s+(?P<suf>Ti SUPER|Ti|SUPER|XTX|XT|GRE))?(?:\s+(?P<var>.+))?$"
)
_ARC_NAME = re.compile(r"^Arc\s+(?P<letter>[AB])(?P<num>\d{3})$")
_CPU_NAMES = (
    ("RYZEN", "RYZEN", re.compile(r"^Ryzen (?P<tier>\d) (?P<num>\d{4})(?P<suf>X3D|XT|X|GT|G|F)?$")),
    ("INTEL", "I", re.compile(r"^(?:Core )?i(?P<tier>\d)-(?P<num>\d{4,5})(?P<suf>[A-Z]*)$")),
    ("ULTRA", "ULTRA", re.compile(r"^Core Ultra (?P<tier>\d) (?P<num>\d{3})(?P<suf>[A-Z]*)$")),
)


def _compact(value: str) -> str:
    return re.sub(r"[\s\-]", "", value).upper()


def gpu_family(chipset: str, count: int = 1) -> Family:
    display = re.sub(r"^(GeForce|Radeon)\s+", "", chipset).strip()
    if match := _ARC_NAME.match(display):
        letter, num = match["letter"], match["num"]
        return Family(
            "gpu",
            chipset,
            display,
            "ARC" + letter + num,
            letter + num,
            group="ARC" + letter,
            number=num,
            count=count,
        )
    if match := _GPU_NAME.match(display):
        pre, num = match["pre"], match["num"]
        suf = _suffix_key(match["suf"])
        var = _compact(match["var"] or "")
        return Family(
            "gpu",
            chipset,
            display,
            pre + num + suf + var,
            num + suf + var,
            pre + num + suf,
            num + suf,
            group=pre,
            number=num,
            suffix=suf,
            count=count,
        )
    return Family("gpu", chipset, display, _compact(display), count=count)


def cpu_family(model_number: str, count: int = 1) -> Family:
    for group, head, pattern in _CPU_NAMES:
        if match := pattern.match(model_number):
            num, suf = match["num"], match["suf"] or ""
            return Family(
                "cpu",
                model_number,
                model_number,
                head + match["tier"] + num + suf,
                num + suf,
                group=group,
                number=num,
                suffix=suf,
                count=count,
            )
    return Family("cpu", model_number, model_number, _compact(model_number), count=count)


def build_index(rows: list[dict], company_id: int) -> CatalogIndex:
    gpus = Counter(r["chipset"] for r in rows if r["category"] == "gpu" and r.get("chipset"))
    cpus = Counter(
        r["model_number"] for r in rows if r["category"] == "cpu" and r.get("model_number")
    )
    families = [gpu_family(name, n) for name, n in gpus.items()]
    families += [cpu_family(name, n) for name, n in cpus.items()]
    return CatalogIndex(families, company_id=company_id)


_TTL_S = 600
_RETRY_S = 30
_cache: dict[int, tuple[float, CatalogIndex]] = {}
_lock = threading.Lock()


def _read_rows(company_id: int) -> list[dict]:
    from app.db.connection import get_connection

    from .parts_db import SHOP_SOURCE

    with closing(get_connection()) as connection, connection.cursor(dictionary=True) as cursor:
        cursor.execute(
            "SELECT p.category, p.model_number, p.specs->>'$.chipset' AS chipset FROM parts p "
            "WHERE p.specs->>'$._provenance.source'=%s AND p.category IN ('gpu','cpu') "
            "AND p.current_price>0",
            (SHOP_SOURCE,),
        )
        return list(cursor.fetchall())


def catalog(company_id: int) -> CatalogIndex:
    """회사의 GPU·CPU 상품군 색인. 이 매장 카탈로그를 쓰는 회사가 아니면 빈 색인입니다."""
    from .parts_db import SHOP_COMPANY_ID

    if company_id != SHOP_COMPANY_ID:
        return CatalogIndex((), status="no_catalog", company_id=company_id)
    now = time.monotonic()
    with _lock:
        cached = _cache.get(company_id)
        if cached and cached[0] > now:
            return cached[1]
        try:
            index = build_index(_read_rows(company_id), company_id)
            _cache[company_id] = (now + _TTL_S, index)
        except Exception:
            index = CatalogIndex.unavailable(company_id)
            _cache[company_id] = (now + _RETRY_S, index)
        return index


def lexicon(index: CatalogIndex) -> Lexicon:
    return Lexicon(
        domain="hardware",
        version=VERSION,
        aliases=aliases(),
        model_numbers=index.model_numbers,
        canonical_rules=CANONICAL_RULES,
        near_words=NEAR_WORDS,
        near_keep=NEAR_KEEP,
    )
