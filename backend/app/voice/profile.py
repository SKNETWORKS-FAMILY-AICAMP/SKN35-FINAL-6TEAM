"""도메인 음성 프로필과 등록부. 음성 엔진은 이 값만 보고, 도메인 지식은 도메인 쪽에 둡니다.

새 도메인을 붙일 때는 엔진 파일을 고치지 않고 프로필 하나를 등록합니다.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import cache

from app.contracts.voice import ReadingEntry
from app.voice.linking import CatalogIndex, Span
from app.voice.normalize import Lexicon


@dataclass(frozen=True)
class VoiceProfile:
    domain: str
    version: str
    catalog: Callable[[int], CatalogIndex]
    lexicon: Callable[[CatalogIndex], Lexicon]
    extract: Callable[[str], list[Span]]
    reading: Callable[[], list[ReadingEntry]]
    transcription_hint: Callable[[], str]
    correction_terms: Callable[[], str]


def _hardware() -> VoiceProfile:
    from app.domains.hardware.pc_consultation import reading, voice_lexicon

    return VoiceProfile(
        domain="hardware",
        version=voice_lexicon.VERSION,
        catalog=voice_lexicon.catalog,
        lexicon=voice_lexicon.lexicon,
        extract=voice_lexicon.extract,
        reading=reading.reading_dictionary,
        transcription_hint=reading.transcription_hint,
        correction_terms=reading.correction_terms,
    )


def _interior() -> VoiceProfile:
    from app.voice.profiles import interior

    return interior.profile()


_FACTORIES: dict[str, Callable[[], VoiceProfile]] = {
    "hardware": _hardware,
    "interior": _interior,
}


@cache
def voice_profile(domain: str = "hardware") -> VoiceProfile:
    try:
        return _FACTORIES[domain]()
    except KeyError:
        raise ValueError(f"음성 프로필이 없는 도메인입니다: {domain}") from None
