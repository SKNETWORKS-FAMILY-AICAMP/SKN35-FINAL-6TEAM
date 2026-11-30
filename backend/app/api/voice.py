"""상담 세션의 음성 경로. 상담 세션 쿠키로 확인합니다.

- 읽기(`/speech`): 합성량을 그 세션의 답 글자에 묶습니다. 답을 아직 못 받은 세션은 고정 문장(ACK_TEXTS)만
  읽을 수 있고, 고정 문장은 서버 캐시에서 다시 씁니다. 꺼져 있거나(기본) 실패하면 프론트는 브라우저 음성으로 읽습니다.
- 받아쓰기(`/transcription`, 누르고 말하기): 소리를 메모리에서 공급자로 한 번 보내고 버립니다. 기본은 꺼짐입니다.
- 받아쓴 글 교정(`/transcript-correction`): 소리가 비슷해 잘못 받아쓴 낱말을 고칩니다. 꺼져 있거나 실패하면
  받은 글을 그대로 돌려줍니다. 글은 저장하지 않습니다.
"""

from threading import Lock

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool

from app.api.pc_sessions import COOKIE, GuestSession, GuestSessions
from app.contracts.voice import (
    SpeechIn,
    SpeechStatusOut,
    TranscriptCorrectionIn,
    TranscriptCorrectionOut,
    TranscriptionOut,
)
from app.voice.correction import CorrectionService, load_correction_settings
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
        if getattr(state, "speech_meter", None) is None:
            state.speech_meter = SessionMeter()
    return state.speech


def _session(request: Request, session_id: str) -> GuestSession:
    sessions: GuestSessions = request.app.state.pc_sessions
    return sessions.read(session_id, request.cookies.get(COOKIE))


def _answer_chars(session: GuestSession) -> int:
    return sum(len(m.content) for m in list(session.messages) if m.role == "assistant")


def _too_many(exc: BudgetExceeded) -> HTTPException:
    return HTTPException(429, str(exc), headers={"Retry-After": str(exc.retry_after)})


@router.get(
    "/speech", response_model=SpeechStatusOut, responses={404: _ERRORS[404]}, tags=["음성 읽기"]
)
def speech_status(request: Request, session_id: str) -> SpeechStatusOut:
    from app.domains.hardware.pc_consultation.reading import reading_dictionary

    _session(request, session_id)
    service = speech_service(request)
    return SpeechStatusOut(
        enabled=service.enabled,
        dictionary=reading_dictionary(),
        transcription=transcription_service(request).enabled,
        correction=correction_service(request).enabled,
    )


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
    session = _session(request, session_id)
    service = speech_service(request)
    meter: SessionMeter = request.app.state.speech_meter
    if not service.enabled:
        raise HTTPException(503, "서버 음성 합성이 꺼져 있습니다.")
    text = body.text
    try:
        meter.hit(session_id)
        audio = service.cached(text)
        if audio is None:
            # 세션 한도는 공유 합성 밖에서 셉니다. 한 세션의 한도 초과가 같은 문장을 기다리는 다른 세션에 번지지 않게.
            if text not in ACK_TEXTS:
                meter.charge(session_id, _answer_chars(session), len(text))
            audio = service.synthesize(text)
    except BudgetExceeded as exc:
        raise _too_many(exc) from None
    except SpeechError as exc:
        raise HTTPException(exc.status, str(exc)) from None
    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})


_AUDIO_BODY = {
    "required": True,
    "content": {kind: {"schema": {"type": "string", "format": "binary"}} for kind in AUDIO_TYPES},
}


@router.post(
    "/transcription",
    tags=["음성 받아쓰기"],
    response_model=TranscriptionOut,
    openapi_extra={"requestBody": _AUDIO_BODY},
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
    _session(request, session_id)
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
    from app.domains.hardware.pc_consultation.reading import transcription_hint

    try:
        text = await run_in_threadpool(
            service.transcribe, session_id, b"".join(chunks), content_type, transcription_hint()
        )
    except BudgetExceeded as exc:
        raise _too_many(exc) from None
    except TranscriptionError as exc:
        raise HTTPException(exc.status, str(exc)) from None
    return TranscriptionOut(text=text)


@router.post(
    "/transcript-correction",
    tags=["음성 받아쓰기"],
    response_model=TranscriptCorrectionOut,
    responses={404: _ERRORS[404]},
)
def correct_transcript(
    request: Request, session_id: str, body: TranscriptCorrectionIn
) -> TranscriptCorrectionOut:
    from app.domains.hardware.pc_consultation.reading import correction_terms

    _session(request, session_id)
    result = correction_service(request).correct(session_id, body.text, correction_terms())
    return TranscriptCorrectionOut(text=result.text, corrected=result.corrected)
