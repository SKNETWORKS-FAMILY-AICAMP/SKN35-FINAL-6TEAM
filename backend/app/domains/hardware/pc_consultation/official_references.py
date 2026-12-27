"""Retrieve reviewed requirement passages for an explicitly named product."""

import json
import re
from datetime import date
from functools import cache
from urllib.parse import urlsplit

from app.core.config import REPO_ROOT
from app.rag.loader import load_corpus
from app.rag.points import build_points

_PATH = REPO_ROOT / "data" / "rag" / "consultation" / "official_references.json"
_SOURCE_FIELDS = ("chunk_key", "title", "url", "text")
_TOPICS = {
    "memory": r"메모리|램|(?<![a-z])(?:ram(?![a-z])|(?:lp)?ddr|(?:so[- ]?)?dimm)",
    "storage": r"저장|ssd|nvme|m\.?\s*2|pci.?e|대역폭",
    "game": r"사양|요구\s*사항|fps|프레임|해상도|권장|돌[아리]|구동|tpm|secure\s*boot|보안\s*부팅",
    "editing": r"편집|사양|요구\s*사항|램|ram|메모리|vram|ssd|4k|gpu|그래픽",
    "encoding": r"인코딩|인코더|녹화|방송|스트리밍|nvenc|quick\s*sync|amf|qsv",
    "cad": r"사양|요구\s*사항|3d|모델링|포인트\s*클라우드|램|ram|메모리|gpu|그래픽",
    "rendering": r"사양|요구\s*사항|렌더링|램|ram|메모리|vram|gpu|그래픽|cpu",
}
_TOPIC_PATTERNS = {topic: re.compile(pattern) for topic, pattern in _TOPICS.items()}
_T14 = re.compile(r"(?<![a-z0-9])t14(?![a-z0-9])")
_THINKPAD = re.compile(r"(?<![a-z])thinkpad(?![a-z])|씽크패드|싱크패드")
_GUIDE_QUESTION = re.compile(r"어디|방법|조회|확인")
_PART_NUMBER = re.compile(r"부품\s*번호|품번|part\s*number")
_FIT_QUESTION = re.compile(
    r"길이|높이|너비|두께|간섭|슬롯|커넥터|"
    r"[0-9]\s*mm|clearance|(?:들어가|장착)[가-힣]{0,8}(?:요|나|까)"
)
_OTHER_PLATFORM = re.compile(
    r"(?<![a-z])(?:macos|macbook|mac|linux|ubuntu|chromeos|chromebook)(?![a-z])"
    r"|맥북|맥os|매킨토시|리눅스|크롬북|(?<![가-힣])맥(?=$|[^가-힣]|에서|으로|용|은|는|을)"
)
_REQUESTED_VERSION = re.compile(
    r"\s*(?:(?:v(?:er(?:sion)?)?\.?|버전)\s*)?"
    r"(\d{2,4}(?:\.\d+)*)(?![\d.a-z]|\s*(?:fps|gb|hz|코어))"
)
_LEADING_VERSION = re.compile(r"(?<![\d.])(\d{2,4}(?:\.\d+)*)\s*버전(?:의)?\s*$")
_OTHER_EDITION = {
    "storage": r"\s*[- ]?\s*max(?![a-z])|\s*맥스",
    "game": r"\s*(?:mobile|모바일|wild\s+rift|와일드\s*리프트)",
    "editing": r"\s*(?:elements|엘리먼츠|rush|러시)",
    "cad": r"\s*lt(?![a-z])",
}
_EDITION_PATTERNS = {topic: re.compile(pattern) for topic, pattern in _OTHER_EDITION.items()}
_LEADING_GAME_EDITION = re.compile(r"(?:mobile|모바일|wild\s+rift|와일드\s*리프트)\s*$")
_EXCLUDED = re.compile(r"\s*(?:[이가은는을를도]\s*)?(?:아니라|아닌|말고|제외)")


def _alias_pattern(aliases: list[str]) -> re.Pattern:
    alternatives = []
    for alias in sorted(aliases, key=len, reverse=True):
        alias = alias.casefold()
        pattern = r"\s+".join(map(re.escape, alias.split()))
        if alias == "롤":
            pattern += r"(?=$|[^가-힣a-z0-9]|은|는|이|가|을|를|도|용|만|로|해|하|돌|과|에)"
        alternatives.append(pattern)
    return re.compile(r"(?<![가-힣a-z0-9])(?:" + "|".join(alternatives) + r")(?![a-z0-9])")


@cache
def _profiles():
    profiles = []
    keys = set()
    for row in json.loads(_PATH.read_text(encoding="utf-8")):
        for field in (*_SOURCE_FIELDS, "publisher", "model", "topic", "checked_on"):
            if not isinstance(row[field], str) or not row[field].strip():
                raise ValueError(f"{_PATH.name}: 비어 있는 필드 {field}")
        key = row["chunk_key"]
        url = urlsplit(row["url"])
        aliases = row["aliases"]
        date.fromisoformat(row["checked_on"])
        if (
            key in keys
            or url.scheme != "https"
            or not url.hostname
            or url.username is not None
            or not isinstance(aliases, list)
            or not aliases
            or not all(isinstance(alias, str) and alias.strip() for alias in aliases)
        ):
            raise ValueError(f"{_PATH.name}: 식별 정보 또는 출처를 확인해 주세요 ({key}).")
        keys.add(key)
        profiles.append((row, _alias_pattern(aliases), _TOPIC_PATTERNS[row["topic"]]))
    return profiles


@cache
def _thinkpad_memory_guide() -> dict:
    passage = next(
        point.payload
        for point in build_points(load_corpus())
        if point.payload["chunk_key"] == "JINBONG:CHK-LNV-001"
        and point.payload["verification_status"] == "verified"
    )
    return {
        "chunk_key": passage["chunk_key"],
        "title": passage["source_title"],
        "url": passage["source_url"],
        "text": passage["chunk_text"],
        "origin": "배포 문단",
    }


def retrieve(question: str) -> list[dict] | None:
    """Return applicable facts, or an empty list for a recognized unsupported scope."""
    text = question.casefold()
    recognized = bool(
        _T14.search(text) and (_TOPIC_PATTERNS["memory"].search(text) or _PART_NUMBER.search(text))
    )
    sources = []
    for row, aliases, topic in _profiles():
        match = aliases.search(text)
        if match is None or not topic.search(text):
            continue
        if row["topic"] not in {"memory", "storage"} and _FIT_QUESTION.search(text):
            continue
        recognized = True
        prefix = text[: match.start()]
        suffix = text[match.end() :]
        trailing_version = _REQUESTED_VERSION.match(suffix)
        after_name = suffix[trailing_version.end() :] if trailing_version else suffix
        if _EXCLUDED.match(after_name):
            continue
        edition = _EDITION_PATTERNS.get(row["topic"])
        if edition and edition.match(after_name):
            continue
        if row["topic"] == "game" and _LEADING_GAME_EDITION.search(prefix):
            continue
        if row.get("platform") == "windows" and _OTHER_PLATFORM.search(text):
            continue
        requested = trailing_version or _LEADING_VERSION.search(prefix)
        if (
            (version := row.get("version"))
            and requested
            and version != requested[1]
            and not version.startswith(requested[1] + ".")
        ):
            continue
        origin = "게임 배급사 공개 자료" if row["topic"] == "game" else "공식 제품·지원 문서"
        sources.append({field: row[field] for field in _SOURCE_FIELDS} | {"origin": origin})
    if (
        not recognized
        and _THINKPAD.search(text)
        and _TOPIC_PATTERNS["memory"].search(text)
        and _GUIDE_QUESTION.search(text)
    ):
        return [_thinkpad_memory_guide()]
    return sources if recognized else None


def verified_answer(question, *, ambiguous_slots=False):
    """단일 공식 문단만 사용한다. 검색어 확장 결과나 다른 제품의 문단은 섞지 않는다."""
    if ambiguous_slots and (
        not re.search(r"슬롯|소켓|so[- ]?dimm", question, re.I)
        or re.search(r"추천|구매|가격|비교|교체해|선택해|예산|주문", question)
    ):
        return None
    sources = retrieve(question)
    if not sources or len(sources) != 1 or not sources[0]["chunk_key"].startswith("PCREF:"):
        return None
    source = sources[0]
    fact = source["text"]
    if ambiguous_slots and not (
        source["chunk_key"].endswith(":MEMORY")
        and "슬롯이 없다" in fact
        and not re.search(r"(?<!lp)ddr[45]", question, re.I)
    ):
        return None
    return {
        "text": fact,
        "sources": sources,
        "intent": "chat",
        "amount": None,
        "retrieval_mode": "keyword",
    }
