"""음성 상담이 같이 쓰는 처리와 PC 상담의 음성 경로. PC 경로는 상담 세션 쿠키로 확인합니다.

가구 상담의 경로는 interior_voice.py 에 있습니다. 로그인과 한도만 거기서 정하고 처리는 여기 함수를 씁니다.

- 읽기(`/speech`): 합성량을 그 세션의 답과 확인 질문 글자에 묶습니다. 둘 다 없는 세션은 고정 문장(ACK_TEXTS)만
  읽을 수 있고, 고정 문장은 서버 캐시에서 다시 씁니다. 꺼져 있거나(기본) 실패하면 프론트는 브라우저 음성으로 읽습니다.
- 받아쓰기(`/transcription`, 누르고 말하기): 소리를 메모리에서 공급자로 한 번 보내고 버립니다. 기본은 꺼짐입니다.
- 받아쓴 글 교정(`/transcript-correction`): 소리가 비슷해 잘못 받아쓴 낱말을 고칩니다. 꺼져 있거나 실패하면
  받은 글을 그대로 돌려줍니다. 글은 저장하지 않습니다.
- 받아쓴 글 확인(`/transcript-check`): 상품 이름을 표준 표기로 바꾸고 매장 카탈로그에 잇습니다. 카탈로그에 없는
  번호면 보내기 전에 고객에게 물을 질문과 후보를 돌려줍니다. 글은 저장하지 않습니다. 세션마다 분당 20번까지입니다.
"""

from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock, Thread

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool

from app.api.pc_sessions import COOKIE, GuestSession, GuestSessions
from app.contracts.voice import (
    SpeechIn,
    SpeechStatusOut,
    TranscriptCheckOut,
    TranscriptConfirmOut,
    TranscriptCorrectionIn,
    TranscriptCorrectionOut,
    TranscriptionOut,
    TranscriptMentionOut,
    TranscriptOptionOut,
    TranscriptTraceOut,
)
from app.voice.check import CheckResult, check_transcript
from app.voice.correction import CorrectionService, load_correction_settings
from app.voice.profile import voice_profile
from app.voice.speech import ACK_TEXTS, SpeechError, SpeechService, load_settings
from app.voice.transcription import (
    AUDIO_TYPES,
    MAX_AUDIO_BYTES,
    TranscriptionError,
    TranscriptionService,
    load_transcription_settings,
)
from app.voice.usage import BudgetExceeded, SessionMeter

router = APIRouter(prefix="/api/pc-consult/sessions/{session_id}")

_setup = Lock()
# 카탈로그 색인 미리 읽기는 한 번에 하나만 돌립니다. 상태 조회가 몰려도 스레드가 쌓이지 않게.
_warming = Lock()
# 상담 답과 상관없이 세션마다 서버 음성으로 읽을 수 있는 글자(화면 안내, 말로 한 결제의 확인 질문 등).
# 짧은 안내 서른 개 안팎입니다. 하루 한도(BUILDWISE_TTS_DAILY_CHARS)는 따로 지킵니다.
SCREEN_SPEECH_CHARS = 1_500
# 받아쓴 글 확인은 세션마다 분당 이만큼까지입니다.
CHECKS_PER_MINUTE = 20

_ERRORS = {
    404: {"description": "상담 세션이 없거나 만료됨"},
    429: {"description": "세션·하루·누적 합성 한도. Retry-After 초 뒤 다시"},
    502: {"description": "음성 합성 실패 또는 잘린 음성"},
    503: {"description": "서버 음성 합성 꺼짐 또는 혼잡"},
}


def transcription_service(request: Request) -> TranscriptionService:
    state = request.app.state
    with _setup:
        if getattr(state, "transcription", None) is None:
            state.transcription = TranscriptionService.from_settings(load_transcription_settings())
    return state.transcription


def correction_service(request: Request) -> CorrectionService:
    state = request.app.state
    with _setup:
        if getattr(state, "correction", None) is None:
            state.correction = CorrectionService.from_settings(load_correction_settings())
    return state.correction


def speech_service(request: Request) -> SpeechService:
    state = request.app.state
    with _setup:
        if getattr(state, "speech", None) is None:
            state.speech = SpeechService.from_settings(load_settings())
    return state.speech


def usage_meter(request: Request, name: str, **limits: int) -> SessionMeter:
    """앱에 하나씩 두는 사용량 기록. 없으면 만듭니다."""
    state = request.app.state
    with _setup:
        if getattr(state, name, None) is None:
            setattr(state, name, SessionMeter(**limits))
        return getattr(state, name)


@dataclass(frozen=True)
class VoiceCaller:
    """음성을 부른 상담. PC 와 가구 상담에서 다른 것만 담습니다."""

    # 한도를 세는 열쇠. PC 는 상담 세션, 가구는 고객 계정입니다.
    key: str
    domain: str
    company_id: int
    # 받은 답의 글자 수. 캐시에 없는 문장이 직전에 센 한도를 넘을 때만 부릅니다.
    answer_chars: Callable[[], int]
    speech_meter: SessionMeter
    check_meter: SessionMeter
    # 카탈로그 색인 미리 읽기의 잠금. 도메인마다 따로 둡니다.
    warming: Lock


def _warm_catalog(profile, company: int, lock: Lock) -> None:
    try:
        profile.catalog(company)
    finally:
        lock.release()


def _too_many(exc: BudgetExceeded) -> HTTPException:
    return HTTPException(429, str(exc), headers={"Retry-After": str(exc.retry_after)})


# ── 상담 종류와 상관없이 같은 처리 ─────────────────────────────────
def status_for(request: Request, caller: VoiceCaller) -> SpeechStatusOut:
    profile = voice_profile(caller.domain)
    # 음성 화면이 열릴 때 카탈로그 색인을 미리 읽어 둡니다. 첫 확인이 DB 를 기다리지 않게.
    lock = caller.warming
    if lock.acquire(blocking=False):
        try:
            Thread(
                target=_warm_catalog, args=(profile, caller.company_id, lock), daemon=True
            ).start()
        except BaseException:
            lock.release()
            raise
    service = speech_service(request)
    service.warm()
    return SpeechStatusOut(
        enabled=service.enabled,
        dictionary=profile.reading(),
        transcription=transcription_service(request).enabled,
        correction=correction_service(request).enabled,
    )


def speak_for(request: Request, caller: VoiceCaller, text: str) -> Response:
    service = speech_service(request)
    service.warm()
    if not service.enabled:
        raise HTTPException(503, "서버 음성 합성이 꺼져 있습니다.")
    try:
        caller.speech_meter.hit(caller.key)
        audio = service.cached(text)
        if audio is None:
            # 세션 한도는 공유 합성 밖에서 셉니다. 한 세션의 한도 초과가 같은 문장을 기다리는 다른 세션에 번지지 않게.
            if text not in ACK_TEXTS:
                caller.speech_meter.charge(caller.key, caller.answer_chars, len(text))
            audio = service.synthesize(text)
    except BudgetExceeded as exc:
        raise _too_many(exc) from None
    except SpeechError as exc:
        raise HTTPException(exc.status, str(exc)) from None
    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})


async def transcribe_for(request: Request, caller: VoiceCaller) -> TranscriptionOut:
    service = transcription_service(request)
    if not service.enabled:
        raise HTTPException(503, "서버 받아쓰기가 꺼져 있습니다.")
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type not in AUDIO_TYPES:
        raise HTTPException(415, "지원하지 않는 소리 형식입니다.")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "소리가 너무 깁니다. 30초 안으로 나누어 말씀해 주세요.")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_AUDIO_BYTES:
            raise HTTPException(413, "소리가 너무 깁니다. 30초 안으로 나누어 말씀해 주세요.")
        chunks.append(chunk)
    if not size:
        raise HTTPException(422, "받은 소리가 없습니다.")
    hint = voice_profile(caller.domain).transcription_hint()
    try:
        text = await run_in_threadpool(
            service.transcribe, caller.key, b"".join(chunks), content_type, hint
        )
    except BudgetExceeded as exc:
        raise _too_many(exc) from None
    except TranscriptionError as exc:
        raise HTTPException(exc.status, str(exc)) from None
    return TranscriptionOut(text=text)


def correct_for(request: Request, caller: VoiceCaller, text: str) -> TranscriptCorrectionOut:
    terms = voice_profile(caller.domain).correction_terms()
    result = correction_service(request).correct(caller.key, text, terms)
    return TranscriptCorrectionOut(text=result.text, corrected=result.corrected)


def _check_out(result: CheckResult) -> TranscriptCheckOut:
    mentions = [
        TranscriptMentionOut(
            heard=item.span.surface,
            status=item.status,
            kind=item.span.kind or (item.families[0].kind if item.families else None),
            product=item.families[0].display if item.status == "linked" else None,
            candidates=[
                f.display for f in (item.families if item.status == "variants" else item.candidates)
            ],
        )
        for item in result.linked
    ]
    confirm = None
    if result.confirm:
        confirm = TranscriptConfirmOut(
            heard=result.confirm.heard,
            question=result.confirm.question,
            options=[
                TranscriptOptionOut(label=o.label, text=o.text) for o in result.confirm.options
            ],
        )
    return TranscriptCheckOut(
        text=result.text,
        confirm=confirm,
        mentions=mentions,
        trace=TranscriptTraceOut(
            original=result.original,
            corrected=result.corrected,
            normalized=result.normalized,
            llm=result.llm,
            catalog=result.catalog,
            dictionary_version=result.version,
            timings_ms=result.timings_ms,
        ),
    )


def check_for(request: Request, caller: VoiceCaller, text: str) -> TranscriptCheckOut:
    try:
        caller.check_meter.hit(caller.key)
    except BudgetExceeded as exc:
        raise _too_many(exc) from None
    profile = voice_profile(caller.domain)
    service = correction_service(request)
    terms = profile.correction_terms()

    def correct(heard: str) -> str | None:
        result = service.correct(caller.key, heard, terms)
        return result.text if result.corrected else None

    result = check_transcript(
        text,
        profile,
        caller.company_id,
        correct=correct if service.enabled else None,
        mode=service.settings.mode,
    )
    if result.confirm:
        caller.speech_meter.grant(caller.key, len(result.confirm.question))
    return _check_out(result)


# ── PC 상담 ──────────────────────────────────────────────────────
def _session(request: Request, session_id: str) -> GuestSession:
    sessions: GuestSessions = request.app.state.pc_sessions
    return sessions.read(session_id, request.cookies.get(COOKIE))


def _answer_chars(session: GuestSession) -> int:
    return sum(len(m.content) for m in list(session.messages) if m.role == "assistant")


def _caller(request: Request, session_id: str) -> VoiceCaller:
    session = _session(request, session_id)
    sessions: GuestSessions = request.app.state.pc_sessions
    return VoiceCaller(
        key=session_id,
        domain="hardware",
        company_id=sessions.company_id,
        answer_chars=lambda: _answer_chars(session),
        speech_meter=usage_meter(request, "speech_meter", base_chars=SCREEN_SPEECH_CHARS),
        check_meter=usage_meter(request, "check_meter", per_minute=CHECKS_PER_MINUTE),
        warming=_warming,
    )


@router.get(
    "/speech", response_model=SpeechStatusOut, responses={404: _ERRORS[404]}, tags=["음성 읽기"]
)
def speech_status(request: Request, session_id: str) -> SpeechStatusOut:
    return status_for(request, _caller(request, session_id))


@router.post(
    "/speech",
    tags=["음성 읽기"],
    response_class=Response,
    responses={
        200: {"content": {"audio/wav": {}}, "description": "문장 하나의 음성(WAV)"},
        **_ERRORS,
    },
)
def synthesize_speech(request: Request, session_id: str, body: SpeechIn) -> Response:
    return speak_for(request, _caller(request, session_id), body.text)


AUDIO_BODY = {
    "required": True,
    "content": {kind: {"schema": {"type": "string", "format": "binary"}} for kind in AUDIO_TYPES},
}


@router.post(
    "/transcription",
    tags=["음성 받아쓰기"],
    response_model=TranscriptionOut,
    openapi_extra={"requestBody": AUDIO_BODY},
    responses={
        404: _ERRORS[404],
        413: {"description": "소리가 너무 김(30초·2MB 넘음)"},
        415: {"description": "지원하지 않는 소리 형식"},
        429: {"description": "세션 요청 빈도·하루 한도. Retry-After 초 뒤 다시"},
        502: {"description": "받아쓰기 실패"},
        503: {"description": "서버 받아쓰기 꺼짐 또는 혼잡"},
    },
)
async def transcribe_speech(request: Request, session_id: str) -> TranscriptionOut:
    return await transcribe_for(request, _caller(request, session_id))


@router.post(
    "/transcript-correction",
    tags=["음성 받아쓰기"],
    response_model=TranscriptCorrectionOut,
    responses={404: _ERRORS[404]},
)
def correct_transcript(
    request: Request, session_id: str, body: TranscriptCorrectionIn
) -> TranscriptCorrectionOut:
    return correct_for(request, _caller(request, session_id), body.text)


@router.post(
    "/transcript-check",
    tags=["음성 받아쓰기"],
    response_model=TranscriptCheckOut,
    responses={
        404: _ERRORS[404],
        429: {"description": "세션마다 분당 확인 횟수를 넘음. Retry-After 초 뒤 다시"},
    },
)
def check_spoken_transcript(
    request: Request, session_id: str, body: TranscriptCorrectionIn
) -> TranscriptCheckOut:
    return check_for(request, _caller(request, session_id), body.text)
