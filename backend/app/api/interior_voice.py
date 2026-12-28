"""가구 상담의 음성 경로. 로그인한 고객만 쓰고, 처리는 PC 상담과 같은 함수(app.api.voice)가 합니다.

- 한도는 상담 번호가 아니라 고객 계정마다 셉니다. 가구 상담 번호는 브라우저가 만들어 보내므로, 번호마다 세면
  새 번호를 보낼 때마다 한도가 새로 생깁니다.
- 읽을 수 있는 글자는 그날(한국 시각) 받은 답에 묶고, 고객 한 명이 서버 하루 한도의 3분의 1을 넘지 않습니다.
  답은 상담 기록에서 글자 수만 셉니다.
- 소리와 받아쓴 글은 저장하지 않습니다.
"""

from contextlib import closing
from datetime import UTC, datetime
from threading import Lock
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.api.interior_consult import _ERRORS, Buyer, _check_request, _ConsultRoute, _db
from app.api.voice import (
    AUDIO_BODY,
    CHECKS_PER_MINUTE,
    SCREEN_SPEECH_CHARS,
    VoiceCaller,
    check_for,
    correct_for,
    speak_for,
    speech_service,
    status_for,
    transcribe_for,
    usage_meter,
)
from app.contracts.voice import (
    SpeechIn,
    SpeechStatusOut,
    TranscriptCheckOut,
    TranscriptCorrectionIn,
    TranscriptCorrectionOut,
    TranscriptionOut,
)
from app.db.accounts import CustomerIdentity
from app.db.connection import get_pooled_connection
from app.voice.usage import KST

router = APIRouter(
    prefix="/api/interior-consult/voice", route_class=_ConsultRoute, responses=_ERRORS
)

# PC 상담이 색인을 읽는 동안에도 가구 색인을 미리 읽습니다.
_warming = Lock()
_WRITE = [Depends(_check_request)]
_FORBIDDEN = {403: {"description": "가구 상담 화면의 요청 헤더가 필요합니다."}}
# DB 연결의 시간대와 created_at 은 모두 UTC 입니다.
_ANSWER_CHARS = (
    "SELECT COALESCE(SUM(CHAR_LENGTH(m.content)),0)"
    " FROM buildwise_interior.consultation_sessions s"
    " JOIN buildwise_interior.consultation_messages m"
    " ON m.company_id=s.company_id AND m.session_id=s.session_id"
    " WHERE s.company_id=%s AND s.customer_id=%s"
    " AND m.role='assistant' AND m.created_at>=%s"
)


def _answer_chars(customer: CustomerIdentity, since: datetime) -> int:
    with closing(get_pooled_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(_ANSWER_CHARS, (customer.company_id, customer.account_id, since))
        return int(cursor.fetchone()[0])


def _caller(request: Request, customer: Buyer) -> VoiceCaller:
    # 한도 열쇠와 답을 세는 구간을 같은 하루로 맞춥니다. 어긋나면 같은 답으로 자정 앞뒤에 두 번 읽습니다.
    today = datetime.now(KST).replace(hour=0, minute=0, second=0, microsecond=0)
    since = today.astimezone(UTC).replace(tzinfo=None)
    return VoiceCaller(
        key=f"interior:{customer.company_id}:{customer.account_id}:{today.date().isoformat()}",
        domain="interior",
        company_id=customer.company_id,
        answer_chars=lambda: _db(_answer_chars, customer, since),
        speech_meter=usage_meter(
            request,
            "interior_speech_meter",
            base_chars=SCREEN_SPEECH_CHARS,
            max_chars=speech_service(request).settings.daily_chars // 3,
        ),
        check_meter=usage_meter(request, "interior_check_meter", per_minute=CHECKS_PER_MINUTE),
        warming=_warming,
    )


type Caller = Annotated[VoiceCaller, Depends(_caller)]


@router.get("/speech", response_model=SpeechStatusOut, tags=["음성 읽기"])
def interior_speech_status(request: Request, caller: Caller) -> SpeechStatusOut:
    return status_for(request, caller)


@router.post(
    "/speech",
    tags=["음성 읽기"],
    dependencies=_WRITE,
    response_class=Response,
    responses={
        200: {"content": {"audio/wav": {}}, "description": "문장 하나의 음성(WAV)"},
        **_FORBIDDEN,
        429: {"description": "고객·하루·누적 합성 한도. Retry-After 초 뒤 다시"},
        502: {"description": "음성 합성 실패 또는 잘린 음성"},
        503: {"description": "서버 음성 합성 꺼짐 또는 혼잡, 상담 기록 연결 실패"},
    },
)
def interior_speech(request: Request, caller: Caller, body: SpeechIn) -> Response:
    return speak_for(request, caller, body.text)


@router.post(
    "/transcription",
    tags=["음성 받아쓰기"],
    dependencies=_WRITE,
    response_model=TranscriptionOut,
    openapi_extra={"requestBody": AUDIO_BODY},
    responses={
        **_FORBIDDEN,
        413: {"description": "소리가 너무 김(30초·2MB 넘음)"},
        415: {"description": "지원하지 않는 소리 형식"},
        429: {"description": "고객 요청 빈도·하루 한도. Retry-After 초 뒤 다시"},
        502: {"description": "받아쓰기 실패"},
        503: {"description": "서버 받아쓰기 꺼짐 또는 혼잡"},
    },
)
async def interior_transcription(request: Request, caller: Caller) -> TranscriptionOut:
    return await transcribe_for(request, caller)


@router.post(
    "/transcript-correction",
    tags=["음성 받아쓰기"],
    dependencies=_WRITE,
    response_model=TranscriptCorrectionOut,
    responses=_FORBIDDEN,
)
def interior_transcript_correction(
    request: Request, caller: Caller, body: TranscriptCorrectionIn
) -> TranscriptCorrectionOut:
    return correct_for(request, caller, body.text)


@router.post(
    "/transcript-check",
    tags=["음성 받아쓰기"],
    dependencies=_WRITE,
    response_model=TranscriptCheckOut,
    responses={
        **_FORBIDDEN,
        429: {"description": "고객마다 분당 확인 횟수를 넘음. Retry-After 초 뒤 다시"},
    },
)
def interior_transcript_check(
    request: Request, caller: Caller, body: TranscriptCorrectionIn
) -> TranscriptCheckOut:
    return check_for(request, caller, body.text)
