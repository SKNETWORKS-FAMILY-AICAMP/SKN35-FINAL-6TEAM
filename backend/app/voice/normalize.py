"""받아쓴 글을 표준 표기로 바꿉니다("알티엑스 오공칠공 티아이" → "RTX 5070 Ti").

엔진은 도메인을 모릅니다. 어떤 말을 무엇으로 바꿀지(별칭), 어떤 수가 모델 번호인지는 도메인 사전이 줍니다.
바꾸는 것은 네 가지뿐입니다.
- 닮은 낱말: 소리가 비슷해 자모 하나가 다르게 적힌 도메인 낱말("보성능" → "고성능")
- 별칭: 한글로 받아쓴 영문 이름·약어·접미사
- 수: 한 자리씩 읽은 수("오공칠공")와 자리로 읽은 수("오천칠십")를 모델 번호로. 모델 맥락일 때만 바꿉니다.
- 수와 단위: "팔백오십 와트" → "850W", "백오십만 원" → "150만 원". 값은 바꾸지 않습니다.
"이삼일", "삼성", "오천 원"처럼 모델 맥락이 아닌 말은 그대로 둡니다.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import cache
from typing import Literal

Role = Literal["term", "prefix", "suffix", "letter", "series"]

# 한 자리씩 읽는 수. 공·영은 모델 번호에서만 씁니다.
DIGIT_WORDS = {
    "공": 0,
    "영": 0,
    "일": 1,
    "이": 2,
    "삼": 3,
    "사": 4,
    "오": 5,
    "육": 6,
    "륙": 6,
    "칠": 7,
    "팔": 8,
    "구": 9,
}
_SINO_DIGITS = {k: v for k, v in DIGIT_WORDS.items() if v}
_SMALL = {"십": 10, "백": 100, "천": 1000}
_BIG = {"만": 10_000, "억": 100_000_000}
# 단위 앞에서만 수로 읽는 영어 숫자("투 테라").
_ENGLISH_DIGITS = {
    "원": 1,
    "투": 2,
    "쓰리": 3,
    "포": 4,
    "파이브": 5,
    "식스": 6,
    "세븐": 7,
    "에잇": 8,
    "나인": 9,
}

# 수 바로 뒤에 오면 붙여 쓰는 단위. 긴 것부터 맞춥니다. 도메인이 더할 수 있습니다.
COMMON_UNITS: tuple[tuple[str, str], ...] = (
    ("기가바이트", "GB"),
    ("테라바이트", "TB"),
    ("기가헤르츠", "GHz"),
    ("메가헤르츠", "MHz"),
    ("센티미터", "cm"),
    ("밀리미터", "mm"),
    ("헤르츠", "Hz"),
    ("와트", "W"),
    ("기가", "GB"),
    ("테라", "TB"),
    ("센티", "cm"),
    ("센치", "cm"),
    ("미리", "mm"),
    ("인치", "인치"),
)

# 바꾼 말 바로 뒤에 붙는 조사. 이것까지는 다음 말을 이어서 바꿉니다("오공칠공이랑라이젠칠").
PARTICLES = tuple(
    sorted(
        [
            "으로는",
            "이에요",
            "이랑요",
            "이랑",
            "으로",
            "에서",
            "까지",
            "부터",
            "하고",
            "이나",
            "에는",
            "에도",
            "보다",
            "처럼",
            "이면",
            "인데",
            "이고",
            "도요",
            "로요",
            "예요",
            "이요",
            "요",
            "랑",
            "에",
            "은",
            "는",
            "이",
            "가",
            "을",
            "를",
            "과",
            "와",
            "도",
            "로",
            "의",
            "나",
            "만",
            "면",
            "고",
        ],
        key=len,
        reverse=True,
    )
)

# 수 뒤에 오면 모델 번호가 아니라 개수·값입니다.
COUNTERS = (
    "원",
    "만",
    "억",
    "년",
    "개",
    "대",
    "명",
    "번",
    "일",
    "주",
    "시간",
    "분",
    "초",
    "살",
    "등",
    "위",
    "점",
    "퍼센트",
    "%",
    "평",
    "배",
    "장",
    "칸",
    "단",
)


@dataclass(frozen=True)
class Alias:
    """`spoken`(받아쓰기에 나오는 표기)을 `canonical` 로 바꿉니다.

    role 은 어디서 바꿀지 정합니다.
    - term: 어디서나(디디알 파이브 → DDR5)
    - prefix: 어디서나. 뒤에 오는 수를 모델 번호로 봅니다(알티엑스 → RTX)
    - suffix: 수 바로 뒤에서만(티아이 → Ti, 엑스 → X)
    - letter: 접두어와 수 사이에서만(아크 비오팔공 → Arc B580)
    - series: 어디서나. 상품 이름 자체라 비슷한 말(받침 하나 차이)은 바꾸지 않고 확인 후보로만 냅니다
    """

    spoken: str
    canonical: str
    role: Role = "term"
    fuzzy: bool = False


@dataclass(frozen=True)
class Lexicon:
    """도메인 사전. 엔진에 넘기는 값만 담습니다."""

    domain: str
    version: str
    aliases: tuple[Alias, ...]
    model_numbers: frozenset[int] = frozenset()
    units: tuple[tuple[str, str], ...] = ()
    # 바꾼 뒤 표기를 고르는 규칙(대소문자, 띄어쓰기). (패턴, 바꿀 글 또는 함수)
    canonical_rules: tuple[tuple[re.Pattern[str], str | Callable[[re.Match[str]], str]], ...] = ()
    # 자모 하나가 다르게 적힌 것을 바로잡을 낱말. 짧은 말은 다른 우리말과 겹쳐서 세 음절부터 넣습니다.
    near_words: tuple[str, ...] = ()
    # near_words 와 자모 하나 차이지만 실제로 쓰는 다른 말. 바꾸지 않습니다.
    near_keep: frozenset[str] = frozenset()
    # 상품 이름처럼 들리지만 따로 쓰는 말. 낱말 첫머리에서 맞으면 그 낱말은 바꾸지도 되묻지도 않습니다.
    keep: re.Pattern[str] | None = None

    def all_units(self) -> tuple[tuple[str, str], ...]:
        merged = {spoken: text for spoken, text in COMMON_UNITS}
        merged.update(dict(self.units))
        return tuple(sorted(merged.items(), key=lambda item: len(item[0]), reverse=True))


@dataclass(frozen=True)
class Edit:
    start: int
    end: int
    before: str
    after: str
    kind: Literal["alias", "number", "unit", "near"]


@dataclass(frozen=True)
class FuzzyHit:
    """비슷하지만 같지 않은 상품 이름. 바꾸지 않고 확인 후보로만 씁니다."""

    start: int
    end: int
    heard: str
    canonical: str


@dataclass
class Normalized:
    text: str
    edits: list[Edit] = field(default_factory=list)
    fuzzy: list[FuzzyHit] = field(default_factory=list)


def _is_hangul(ch: str) -> bool:
    return "가" <= ch <= "힣"


def _alias_pattern(spoken: str) -> re.Pattern[str]:
    chars = [c for c in spoken if not c.isspace()]
    return re.compile(r"\s?".join(re.escape(c) for c in chars), re.IGNORECASE)


def parse_sino(text: str, start: int) -> tuple[int, int] | None:
    """자리로 읽은 수(오천칠십, 백오십만)를 가장 길게 읽습니다. (값, 끝 위치)."""
    total = section = 0
    digit: int | None = None
    last_small = 10_000
    best: tuple[int, int] | None = None
    i = start
    while i < len(text):
        ch = text[i]
        if ch in _SINO_DIGITS:
            if digit is not None:
                break
            digit = _SINO_DIGITS[ch]
        elif ch in _SMALL:
            unit = _SMALL[ch]
            if unit >= last_small:
                break
            section += (digit if digit is not None else 1) * unit
            last_small = unit
            digit = None
        elif ch in _BIG:
            if section == 0 and digit is None and total == 0:
                break
            total += (section + (digit or 0) or 1) * _BIG[ch]
            section, digit, last_small = 0, None, 10_000
        else:
            break
        i += 1
        best = (total + section + (digit or 0), i)
    return best


_MIXED_HEAD = re.compile(r"(\d{1,4})([천백십])")
_ARABIC_REST = re.compile(r"\d{1,3}(?!\d)")
_SINO_OF = "공일이삼사오육칠팔구"


def parse_mixed(text: str, start: int) -> tuple[int, int] | None:
    """숫자와 한글 자릿수가 섞인 수("3백만", "2백50만", "4천구십"). (값, 끝 위치)."""
    head = _MIXED_HEAD.match(text, start)
    if not head:
        return None
    unit = _SMALL[head.group(2)]
    value = int(head.group(1)) * unit
    end = head.end()
    rest = _ARABIC_REST.match(text, end)
    if rest and int(rest.group()) < unit:
        value, end = value + int(rest.group()), rest.end()
    else:
        sino = parse_sino(text, end)
        if sino and sino[0] < unit:
            value, end = value + sino[0], sino[1]
    if text.startswith("만", end):
        value, end = value * 10_000, end + 1
    return value, end


def _room(value: int) -> int:
    """앞 수가 비워 둔 자리. 백은 100, 이십은 10, 삼은 0 입니다."""
    return next((step for step in (1000, 100, 10) if value and value % step == 0), 0)


def _continuation(text: str, end: int, value: int) -> tuple[int, int] | None:
    """띄어 받아쓴 나머지 자리("오천 칠십", "4천 90"). 앞 수가 비워 둔 자리보다 작을 때만 잇습니다."""
    room = _room(value)
    if not room or text[end : end + 1] != " ":
        return None
    rest = _ARABIC_REST.match(text, end + 1)
    if rest and 0 < int(rest.group()) < room:
        return value + int(rest.group()), rest.end()
    sino = parse_sino(text, end + 1)
    if sino and 0 < sino[0] < room:
        return value + sino[0], sino[1]
    return None


_POINT = re.compile(r"\s?점\s?([공영일이삼사오육칠팔구](?:\s?[공영일이삼사오육칠팔구])?)")
_MAN_DIGITS = re.compile(r"(\d{1,3})만")


def _split_man(text: str, end: int, value: int) -> tuple[int, int] | None:
    """띄어 받아쓴 만 단위("백 이십만", "천 오백만"). (만의 개수, 끝 위치)."""
    if value >= 10_000 or text[end : end + 1] != " ":
        return None
    if digits := _MAN_DIGITS.match(text, end + 1):
        rest, stop = int(digits.group(1)), digits.end()
    else:
        sino = parse_sino(text, end + 1)
        if not sino or sino[0] % 10_000 or text[sino[1] - 1] != "만":
            return None
        rest, stop = sino[0] // 10_000, sino[1]
    return (value + rest, stop) if 0 < rest < _room(value) else None


def _won(text: str, count: int, end: int) -> tuple[str, int]:
    """만 뒤에 띄어 받아쓴 나머지 금액("이십만 오천 원")까지 숫자로 적습니다. (글, 끝 위치)."""
    if text[end : end + 1] == " ":
        rest = parse_sino(text, end + 1)
        if rest and 0 < rest[0] < 10_000 and re.match(r"\s?원", text[rest[1] :]):
            return f"{count}만 {rest[0]}", rest[1]
    return f"{count}만", end


def _digit_run(text: str, start: int) -> str:
    end = start
    while end < len(text) and text[end] in DIGIT_WORDS:
        end += 1
    run = text[start:end]
    # "오공칠공이랑"의 이는 조사입니다.
    if len(run) >= 4 and run[-1] == "이" and end < len(text) and _is_hangul(text[end]):
        run = run[:-1]
    return run


class _Scanner:
    def __init__(self, lexicon: Lexicon):
        self.lexicon = lexicon
        self.aliases = sorted(
            ((alias, _alias_pattern(alias.spoken)) for alias in lexicon.aliases),
            key=lambda item: len(item[0].spoken.replace(" ", "")),
            reverse=True,
        )
        self.units = lexicon.all_units()
        self.fuzzy_targets = [a for a in lexicon.aliases if a.fuzzy]

    # ── 앞을 보는 도우미 ─────────────────────────────────────────
    def alias_at(self, text: str, i: int, roles: Iterable[Role]) -> tuple[Alias, int] | None:
        wanted = set(roles)
        for alias, pattern in self.aliases:
            if alias.role not in wanted:
                continue
            match = pattern.match(text, i)
            if match and self._right_ok(text, match.end()):
                return alias, match.end()
        return None

    def _right_ok(self, text: str, end: int) -> bool:
        """바꾼 말 오른쪽이 다른 낱말의 한가운데가 아닌지."""
        if end >= len(text) or not _is_hangul(text[end]):
            return True
        if any(text.startswith(p, end) for p in PARTICLES):
            return True
        if text[end] in DIGIT_WORDS:
            return True
        return any(p.match(text, end) for _, p in self.aliases)

    def unit_at(self, text: str, i: int) -> tuple[str, int] | None:
        j = i + 1 if i < len(text) and text[i] == " " else i
        for spoken, symbol in self.units:
            if text.startswith(spoken, j):
                return symbol, j + len(spoken)
        return None

    def suffix_follows(self, text: str, i: int) -> bool:
        j = i + 1 if i < len(text) and text[i] == " " else i
        return self.alias_at(text, j, ("suffix",)) is not None

    @staticmethod
    def counter_follows(text: str, i: int) -> bool:
        j = i + 1 if i < len(text) and text[i] == " " else i
        return any(text.startswith(word, j) for word in COUNTERS)


def _convert(
    source: str,
    start: int,
    parsed: tuple[int, int],
    scan: _Scanner,
    lexicon: Lexicon,
    context: str | None,
    unit_only: bool = False,
) -> tuple[str, int, Literal["number", "unit"], Literal["number", None]] | None:
    """읽은 수를 바꿀지 정합니다. (바꿀 글, 끝 위치, 종류, 다음 맥락) 또는 그대로 둘 때 None."""
    value, end = parsed
    unit = scan.unit_at(source, end)
    if unit:
        symbol, unit_end = unit
        return f"{value}{symbol}", unit_end, "unit", None
    if unit_only:
        return None
    # 소수와 띄어 받아쓴 수는 끝까지 읽습니다. 반만 바꾸면 값이 달라집니다("삼 점 오 미터", "팔백 오십 와트").
    point = _POINT.match(source, end)
    if point and (unit := scan.unit_at(source, point.end())):
        decimals = "".join(str(DIGIT_WORDS[c]) for c in point.group(1) if c != " ")
        return f"{value}.{decimals}{unit[0]}", unit[1], "unit", None
    joined = _continuation(source, end, value)
    if joined and (unit := scan.unit_at(source, joined[1])):
        return f"{joined[0]}{unit[0]}", unit[1], "unit", None
    man = _split_man(source, end, value)
    if source[start:end].endswith("만") and value % 10_000 == 0:
        man = value // 10_000, end
    if man:
        text, stop = _won(source, *man)
        return text, stop, "number", None
    for candidate, candidate_end in ([joined] if joined else []) + [(value, end)]:
        known = candidate in lexicon.model_numbers and candidate >= 1000 and candidate % 1000 != 0
        if (
            (context in ("prefix", "letter") and candidate >= 100)
            or (scan.suffix_follows(source, candidate_end) and candidate >= 100)
            or (known and not scan.counter_follows(source, candidate_end))
        ):
            return str(candidate), candidate_end, "number", "number"
    return None


def normalize(text: str, lexicon: Lexicon) -> Normalized:
    """받아쓴 글 하나를 표준 표기로 바꿉니다. 같은 글을 다시 넣어도 결과가 같습니다."""
    cleaned, edits = _fix_near_words(" ".join(text.split()), lexicon)
    # 받아쓰기가 0(공)과 붙여 쓴 아라비아 숫자("4공 9공", "오공 7공")는 한글 숫자로 맞춰 한 번에 읽습니다.
    source = re.sub(r"(?<=[공영])\d|\d(?=[공영])", lambda m: _SINO_OF[int(m.group())], cleaned)
    scan = _Scanner(lexicon)
    out: list[str] = []
    i = 0
    boundary = True
    context: Literal["prefix", "number", "letter", None] = None

    def emit(start: int, end: int, after: str, kind: Literal["alias", "number", "unit"]) -> None:
        # 띄어 쓰지 않고 받아쓴 말("라이젠칠구팔공공")을 바꾸면 "Ryzen 7" 과 "9800" 이 붙지 않게 띕니다.
        if (
            out
            and out[-1][-1:].isalnum()
            and after[:1].isalnum()
            and context in ("prefix", "number")
            and not _is_hangul(out[-1][-1])
        ):
            out.append(" ")
        out.append(after)
        if source[start:end] != after:
            edits.append(Edit(start, end, source[start:end], after, kind))

    while i < len(source):
        ch = source[i]
        if ch == " ":
            out.append(" ")
            i += 1
            boundary = True
            continue
        if not _is_hangul(ch):
            # 영문·숫자는 그대로 두고 맥락만 봅니다. 수 뒤의 단위("850와트")는 여기서 붙입니다.
            j = i
            while j < len(source) and not _is_hangul(source[j]) and source[j] != " ":
                j += 1
            word = source[i:j]
            mixed = parse_mixed(source, i) if word.isdigit() else None
            if mixed and (converted := _convert(source, i, mixed, scan, lexicon, context)):
                after, end, kind, context = converted
                emit(i, end, after, kind)
                i, boundary = end, True
                continue
            out.append(word)
            if re.fullmatch(r"[\d,.]*\d", word):
                unit = scan.unit_at(source, j)
                if unit:
                    symbol, end = unit
                    out.pop()
                    emit(i, end, word + symbol if symbol != "인치" else word + "인치", "unit")
                    i, boundary, context = end, True, None
                    continue
                context = "number"
            elif re.search(r"[A-Za-z]", word):
                context = (
                    "prefix" if re.fullmatch(r"(?i)rtx|gtx|rx|arc|ryzen|i[3579]", word) else None
                )
            i, boundary = j, True
            continue
        if not boundary:
            out.append(ch)
            i += 1
            continue

        # 0) 상품 이름처럼 들리는 다른 말은 그대로 둡니다.
        kept = lexicon.keep.match(source, i) if lexicon.keep else None
        if kept:
            out.append(kept.group())
            i, boundary, context = kept.end(), False, None
            continue

        # 1) 별칭
        roles: list[Role] = ["term", "prefix", "series"]
        if context == "number":
            roles.append("suffix")
        if context == "prefix":
            roles.append("letter")
        hit = scan.alias_at(source, i, roles)
        if (
            hit
            and hit[0].role == "letter"
            and not (hit[1] < len(source) and source[hit[1]] in DIGIT_WORDS)
        ):
            hit = None
        if hit:
            alias, end = hit
            emit(i, end, alias.canonical, "alias")
            context = {"prefix": "prefix", "letter": "letter", "suffix": "number"}.get(alias.role)
            i, boundary = end, True
            continue

        # 2) 한 자리씩 읽은 수(오공칠공). 접두어 뒤에서 둘로 쪼개 받아쓴 것("오공 칠공")은 잇습니다.
        run = _digit_run(source, i)
        if len(run) == 2 and (context == "prefix" or "공" in run or "영" in run):
            after = i + 2
            if after < len(source) and source[after] == " ":
                head = "".join(str(DIGIT_WORDS[c]) for c in run)
                tail = _digit_run(source, after + 1)
                arabic = re.compile(r"\d{2}(?!\d)").match(source, after + 1)
                if len(tail) == 2 or arabic:
                    rest = (
                        "".join(str(DIGIT_WORDS[c]) for c in tail)
                        if len(tail) == 2
                        else arabic.group()  # type: ignore[union-attr]
                    )
                    emit(i, after + 3, head + rest, "number")
                    i, boundary, context = after + 3, True, "number"
                    continue
        if len(run) >= 3:
            end = i + len(run)
            modelish = (
                "공" in run
                or "영" in run
                or context in ("prefix", "letter")
                or scan.suffix_follows(source, end)
            )
            if modelish:
                digits = "".join(str(DIGIT_WORDS[c]) for c in run)
                emit(i, end, digits, "number")
                i, boundary, context = end, True, "number"
                continue

        # 3) 자리로 읽은 수(오천칠십, 팔백오십 와트, 백오십만 원)
        parsed = parse_sino(source, i)
        english = None
        if parsed is None:
            for word, value in _ENGLISH_DIGITS.items():
                if source.startswith(word, i) and scan.unit_at(source, i + len(word)):
                    english = (value, i + len(word))
                    break
        if parsed or english:
            converted = _convert(
                source, i, parsed or english, scan, lexicon, context, parsed is None
            )  # type: ignore[arg-type]
            if converted:
                after, end, kind, context = converted
                emit(i, end, after, kind)
                i, boundary = end, True
                continue

        # 4) 바꾼 말 뒤의 조사는 건너뛰고 다음 말을 계속 봅니다.
        if context is not None:
            particle = next((p for p in PARTICLES if source.startswith(p, i)), None)
            if particle:
                out.append(particle)
                i += len(particle)
                context = None
                boundary = True
                continue

        out.append(ch)
        i += 1
        boundary = False
        context = None

    result = "".join(out)
    for pattern, replacement in lexicon.canonical_rules:
        result = pattern.sub(replacement, result)
    result = " ".join(result.split())
    return Normalized(result, edits, _fuzzy_hits(result, scan))


# ── 소리가 비슷한 말 ────────────────────────────────────────────────
_CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
_JONG = " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"


def jamo(text: str) -> str:
    parts: list[str] = []
    for ch in text:
        if _is_hangul(ch):
            code = ord(ch) - 0xAC00
            parts += [_CHO[code // 588], _JUNG[(code % 588) // 28]]
            if code % 28:
                parts.append(_JONG[code % 28])
        else:
            parts.append(ch)
    return "".join(parts)


def _edit_distance(a: str, b: str, limit: int) -> int:
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def _strip_particle(word: str) -> str:
    for particle in PARTICLES:
        if word.endswith(particle) and len(word) - len(particle) >= 2:
            return word[: -len(particle)]
    return word


@dataclass(frozen=True)
class _NearTarget:
    word: str
    flat: str
    shape: str
    limit: int


@cache
def _near_targets(words: tuple[str, ...]) -> dict[int, tuple[_NearTarget, ...]]:
    """묶어 볼 낱말 수마다 비교할 말. 한 낱말로 붙여 쓴 "코어울트라"도 봅니다."""
    by_size: dict[int, list[_NearTarget]] = {1: []}
    for word in words:
        flat = word.replace(" ", "")
        # 다섯 음절부터는 자모 둘이 달라도 다른 우리말과 겹치지 않습니다.
        target = _NearTarget(word, flat, jamo(flat), 2 if len(flat) >= 5 else 1)
        by_size[1].append(target)
        if " " in word:
            by_size.setdefault(word.count(" ") + 1, []).append(target)
    return {size: tuple(targets) for size, targets in sorted(by_size.items(), reverse=True)}


def _stems(word: str) -> list[str]:
    """낱말과, 끝의 조사를 하나·둘 뗀 꼴("보성능으로요" → "보성능으로" → "보성능"). 긴 것부터."""
    stems = [word]
    for stem in stems:
        if len(word) - len(stem) < 4:
            stems += [
                stem[: -len(p)]
                for p in PARTICLES
                if stem.endswith(p) and len(stem) - len(p) >= 2 and stem[: -len(p)] not in stems
            ]
    return sorted(stems, key=len, reverse=True)


def _nearest(stem: str, targets: tuple[_NearTarget, ...]) -> str | None:
    """가장 가까운 낱말 하나. 없거나 같은 거리에 둘이면 None."""
    shape = jamo(stem)
    best: list[tuple[int, str]] = []
    for target in targets:
        # 자모 하나로는 음절 수가 안 바뀌고, 다른 음절 수도 허용 차이를 넘지 못합니다.
        if abs(len(stem) - len(target.flat)) >= target.limit:
            continue
        if len(stem) == len(target.flat) and (
            sum(a != b for a, b in zip(stem, target.flat, strict=True)) > target.limit
        ):
            continue
        distance = _edit_distance(shape, target.shape, target.limit)
        if 0 < distance <= target.limit:
            best.append((distance, target.word))
    best.sort()
    if not best or (len(best) > 1 and best[0][0] == best[1][0]):
        return None
    return best[0][1]


def _fix_near_words(text: str, lexicon: Lexicon) -> tuple[str, list[Edit]]:
    """자모 하나가 다르게 적힌 도메인 낱말을 바로잡습니다. 이미 맞는 말과 실제로 쓰는 다른 말은 둡니다."""
    if not lexicon.near_words:
        return text, []
    words = list(re.finditer(r"[가-힣]+", text))
    out: list[str] = []
    edits: list[Edit] = []
    cursor = i = 0
    while i < len(words):
        step = 1
        for size, targets in _near_targets(lexicon.near_words).items():
            group = words[i : i + size]
            start, end = group[0].start(), group[-1].end()
            # 띄어쓰기 하나로 이어진 말만 묶습니다.
            if len(group) < size or text[start:end].count(" ") != size - 1:
                continue
            heard = "".join(match.group() for match in group)
            if any(heard.startswith(target.flat) for target in targets):
                step = size
                break
            last = group[-1].group()
            forms = [heard[: len(heard) - len(last) + len(stem)] for stem in _stems(last)]
            if any(form in lexicon.near_keep for form in forms):
                continue
            found = next(
                ((w, form) for form in forms if len(form) >= 3 and (w := _nearest(form, targets))),
                None,
            )
            if found:
                word, form = found
                stop = end - (len(heard) - len(form))
                out += [text[cursor:start], word]
                edits.append(Edit(start, stop, text[start:stop], word, "near"))
                cursor, step = stop, size
                break
        i += step
    out.append(text[cursor:])
    return "".join(out), edits


def _fuzzy_hits(text: str, scan: _Scanner) -> list[FuzzyHit]:
    if not scan.fuzzy_targets:
        return []
    keep = scan.lexicon.keep
    hits: list[FuzzyHit] = []
    targets = [(a, jamo(a.spoken.replace(" ", ""))) for a in scan.fuzzy_targets]
    for match in re.finditer(r"[가-힣]{2,}", text):
        if keep and keep.match(text, match.start()):
            continue
        word = _strip_particle(match.group())
        shape = jamo(word)
        best = None
        for alias, target in targets:
            if alias.spoken.replace(" ", "") == word:
                best = None
                break
            if len(word) >= 2 and _edit_distance(shape, target, 1) == 1:
                best = alias
        if best:
            hits.append(FuzzyHit(match.start(), match.start() + len(word), word, best.canonical))
    return hits
