"""Catalog, RAG and approval operations for the active PC storefront."""

import asyncio
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException, Path, Query, Request, Response
from fastapi.responses import StreamingResponse
from mysql.connector import Error as MySQLError
from starlette.concurrency import run_in_threadpool

from app import recorder
from app.api.customers import session_from_cookie
from app.api.pc_sessions import COOKIE, SESSION_TTL, GuestSession, GuestSessions
from app.consultation import safety
from app.contracts import pc_consult as c
from app.contracts.customer import PcCustomerSessionMode
from app.contracts.schemas import AgentEventOut, Team
from app.db.accounts import AccountUnavailable
from app.db.reference_quotes import ReferenceQuoteConflict
from app.recorder import purchases

PREFIX = "/api/pc-consult"
router = APIRouter(prefix=PREFIX, tags=["PC 상담"])


def _sessions(request: Request) -> GuestSessions:
    return request.app.state.pc_sessions


def _check_owner(request: Request, session: GuestSession, *, revalidate: bool) -> None:
    if session.log.customer_id is None:
        return
    current = session_from_cookie(request, "pc", revalidate=revalidate)
    if current is None or (
        current.identity.company_id,
        current.identity.account_id,
    ) != (session.log.company_id, session.log.customer_id):
        raise HTTPException(404, "상담 세션이 없거나 만료되었습니다. 새 상담을 시작해 주세요.")


def _read_session(request: Request, session_id: str, *, revalidate: bool = True) -> GuestSession:
    session = _sessions(request).read(session_id, request.cookies.get(COOKIE))
    _check_owner(request, session, revalidate=revalidate)
    return session


@contextmanager
def _visit_session(request: Request, session_id: str, *, closing_it: bool = False):
    with _sessions(request).visit(session_id, request.cookies.get(COOKIE)) as session:
        _check_owner(request, session, revalidate=True)
        # 끝낸 상담은 읽기만 합니다.
        if session.closed and request.method != "GET" and not closing_it:
            raise HTTPException(409, "끝낸 상담입니다. 새 상담을 시작해 주세요.")
        try:
            yield session
        except (MySQLError, OSError) as exc:
            raise HTTPException(503, "상담 기록을 저장할 수 없습니다. 다시 시도해 주세요.") from exc


def _call(function: Callable, *args, **kwargs):
    from app.domains.hardware.pc_consultation.advisor import AdvisorError
    from app.domains.hardware.pc_consultation.flow import ClarificationNeeded, InputError
    from app.domains.hardware.pc_consultation.parts_db import PartsCatalogError

    try:
        return function(*args, **kwargs)
    except ClarificationNeeded:
        raise
    except InputError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (PartsCatalogError, AdvisorError) as exc:
        raise HTTPException(503, str(exc)) from exc


def _refuse_blocked(session: GuestSession) -> None:
    """관리자가 차단한 고객은 새 상담 말, 견적 승인, 결제를 못 한다. 손님은 해당 없다."""
    safety.require_active("pc", session.log.customer_id)


@contextmanager
def _operation(request, session_id, team, label, *, survey=None, gate=False):
    with _visit_session(request, session_id) as session:
        if gate:
            _refuse_blocked(session)
        if survey is not None:
            session.check_survey(survey)
        with session.work(team, label) as validation_stage:
            yield session, validation_stage


@router.post(
    "/sessions",
    response_model=c.SessionOut,
    status_code=201,
    responses={401: {"description": "고객 로그인이 필요하거나 세션이 만료되었습니다."}},
)
def create_session(
    request: Request,
    response: Response,
    mode: Annotated[
        PcCustomerSessionMode | None, Header(alias="X-Buildwise-Customer-Session")
    ] = None,
):
    customer = None
    if mode != "guest":
        customer = getattr(request.state, "pc_customer", None)
        if customer is None:
            current = session_from_cookie(request, "pc", revalidate=True)
            customer = current.identity if current else None
    if mode == "required" and customer is None:
        raise HTTPException(401, "고객 로그인이 만료되었습니다. 다시 로그인해 주세요.")
    session = _sessions(request).create(customer=customer)
    try:
        attach = recorder.attach_customer if customer else recorder.attach
        attach(
            session.log,
            request.app.state.pc_recorder,
            traffic_header=request.headers.get("X-Buildwise-Traffic"),
        )
    except AccountUnavailable as exc:
        _sessions(request).discard(session.log.id)
        raise HTTPException(401, "구매자 계정을 확인할 수 없습니다. 다시 로그인해 주세요.") from exc
    except (MySQLError, OSError, ValueError) as exc:
        _sessions(request).discard(session.log.id)
        raise HTTPException(503, "상담 기록을 시작할 수 없습니다. 다시 시도해 주세요.") from exc
    response.set_cookie(
        COOKIE,
        session.token,
        path=f"{PREFIX}/sessions/{session.log.id}",
        max_age=SESSION_TTL,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )
    response.headers["Cache-Control"] = "no-store"
    return c.SessionOut(session_id=session.log.id)


@router.post("/sessions/{session_id}/complete", status_code=204)
def complete_session(request: Request, session_id: str) -> None:
    with _visit_session(request, session_id, closing_it=True) as session:
        if not session.closed and session.log.record is not None:
            session.log.record("close", dict)
        session.closed = True


@router.get("/sessions/{session_id}/parts", response_model=list[c.Part])
def search_parts(
    request: Request,
    session_id: str,
    category: c.Category,
    query: Annotated[str, Query(max_length=150)] = "",
):
    from app.domains.hardware.pc_consultation import service

    with _visit_session(request, session_id):
        return _call(service.search_parts, category, query)


@router.post("/sessions/{session_id}/plan", response_model=c.PlanOut)
def plan(request: Request, session_id: str, body: c.PlanIn):
    from app.domains.hardware.pc_consultation import service
    from app.domains.hardware.pc_consultation.flow import ClarificationNeeded

    with _visit_session(request, session_id) as session:
        prior_version = session.log.current_requirement_version
        session.log.current_requirement_version = prior_version + 1
        try:
            with session.work(Team.consultation, "상담 조건 분석"):
                inputs = session.survey_inputs(body.survey)
                inputs.update(_design={}, _assessments={}, _history=session.history())
                if session.conditions is not None:
                    inputs["_prior_note"] = session.condition_note
                try:
                    result = c.PlanOut.model_validate(_call(service.plan, inputs))
                except ClarificationNeeded as exc:
                    session.add_message("assistant", str(exc))
                    session.pending_survey = body.survey
                    raise
                recorder.requirements(session.log, body.survey)
                session.design = inputs["_design"]
                session.conditions = inputs.get("_conditions")
                session.condition_note = inputs.get("problemNote", "")
                session.assessments = inputs["_assessments"]
                session.candidate_explanations.clear()
                session.draft = session.draft_input = None
                session.survey = body.survey
                session.pending_survey = None
                return result
        except Exception:
            session.log.current_requirement_version = prior_version
            raise


@router.post("/sessions/{session_id}/candidates", response_model=c.CandidatesOut)
def candidates(request: Request, session_id: str, body: c.CandidatesIn):
    from app.domains.hardware.pc_consultation import service

    with _operation(request, session_id, Team.design, "부품 후보 조회", survey=body.survey) as (
        session,
        stage,
    ):
        details = {}
        gpu_target = None
        if body.category == "gpu":
            previous = session.candidate_explanations.get("gpu", {})
            # Return a ranked prefix. Repeating the same lookup extends it using the session's
            # cached performance decisions. Prices and compatibility are checked on every read.
            gpu_target = len(previous["shown"]) + 1 if previous.get("request") == body else 1
            details["request"] = body
        result = c.CandidatesOut.model_validate(
            _call(
                service.candidates,
                {**body.model_dump(), "survey": session.survey_inputs(body.survey, body.cooling)},
                validation_stage=stage,
                explanation=details,
                gpu_target=gpu_target,
            )
        )
        session.candidate_explanations.pop(body.category, None)
        session.candidate_explanations[body.category] = details
        return result


@router.post("/sessions/{session_id}/validations", response_model=c.ValidationOut)
def validate(request: Request, session_id: str, body: c.SelectionIn):
    from app.domains.hardware.pc_consultation import service

    with _operation(
        request, session_id, Team.validation, "선택 부품 호환성 검사", survey=body.survey
    ) as (session, _):
        result = c.ValidationOut.model_validate(
            _call(service.validate, session.survey_inputs(body.survey, body.cooling), body.selected)
        )
        recorder.validation(session.log, result)
        return result


@router.post("/sessions/{session_id}/rebalance", response_model=c.RebalanceOut)
def rebalance(request: Request, session_id: str, body: c.RebalanceIn):
    from app.domains.hardware.pc_consultation import service

    with _operation(request, session_id, Team.design, "예산 조정안 계산", survey=body.survey) as (
        session,
        _,
    ):
        return c.RebalanceOut.model_validate(
            _call(
                service.rebalance,
                {
                    **body.model_dump(exclude={"amount"}),
                    "survey": session.survey_inputs(body.survey, body.cooling),
                },
                body.amount,
            )
        )


def _quote(
    body: c.QuoteIn, session: GuestSession, quote_id: str, created_at: datetime, validation_stage
) -> c.QuoteOut:
    from app.domains.hardware.pc_consultation import service

    data = _call(
        service.quote,
        session.survey_inputs(body.survey, body.cooling),
        body.selected,
        validation_stage=validation_stage,
    )
    return c.QuoteOut(
        **data,
        quote_id=quote_id,
        consultation_id=session.log.id,
        version=body.version,
        created_at=created_at,
        currency="KRW",
        status="DRAFT",
    )


@router.post("/sessions/{session_id}/quotes", response_model=c.QuoteOut)
def create_quote(request: Request, session_id: str, body: c.QuoteIn):
    with _visit_session(request, session_id) as session:
        session.check_survey(body.survey)
        if session.draft and session.draft_input == body:
            if (
                session.draft.status == "DRAFT"
                and session.draft_preferences != session.candidate_preferences
            ):
                with session.work(Team.quotation, "상담 조건으로 견적 재검증") as stage:
                    checked = _quote(
                        body, session, session.draft.quote_id, session.draft.created_at, stage
                    )
                    if checked != session.draft:
                        raise HTTPException(
                            409, "견적 조건이 바뀌었습니다. 새 견적을 만들어 주세요."
                        )
                    session.draft_preferences = session.candidate_preferences.copy()
            return session.draft
        expected = session.draft.version + 1 if session.draft else 1
        if body.version != expected:
            raise HTTPException(409, "견적 버전이 변경되었습니다. 최신 견적을 확인해 주세요.")
        with session.work(Team.quotation, "현재 가격으로 견적 계산") as stage:
            draft = _quote(body, session, str(uuid4()), datetime.now(UTC), stage)
            session.draft, session.draft_input = draft, body
            session.draft_preferences = session.candidate_preferences.copy()
            return draft


@router.post("/sessions/{session_id}/quotes/{version}/confirm", response_model=c.ReceiptOut)
def confirm_quote(
    request: Request, session_id: str, version: Annotated[int, Path(gt=0)], body: c.ConfirmIn
):
    with _visit_session(request, session_id) as session:
        _refuse_blocked(session)
        draft, original = session.draft, session.draft_input
        if not draft or not original or draft.version != version or draft.quote_id != body.quote_id:
            raise HTTPException(409, "현재 견적만 승인할 수 있습니다. 최신 견적을 확인해 주세요.")
        if draft.status != "CONFIRMED":
            with session.work(Team.quotation, "견적 재검증 및 승인", final=True) as stage:
                current = _quote(original, session, draft.quote_id, draft.created_at, stage)
                if draft != current:
                    # Keep the shown draft available. A new version requires a deliberate review.
                    raise HTTPException(
                        409, "가격 또는 검증 근거가 바뀌었습니다. 새 견적을 만들어 주세요."
                    )
                validation = current.validation
                if validation.status == "FAIL" or validation.workflow_status not in {
                    None,
                    "completed",
                }:
                    raise HTTPException(
                        409, validation.workflow_reason or "검증을 마친 뒤 승인할 수 있습니다."
                    )
                if validation.status != "PASS" and not body.accept_conditions:
                    raise HTTPException(422, "조건부·미확인 호환 항목을 확인한 후 승인해 주세요.")
                draft = draft.model_copy(update={"status": "CONFIRMED"})
                session.draft = draft
            session.approval_run_id = session.log.events[-1].run_id
        return c.ReceiptOut(quote=draft, message="현재 상담 세션에서 견적을 승인했습니다.")


@router.post("/sessions/{session_id}/purchases", response_model=c.PurchaseOut)
def record_purchase(request: Request, session_id: str, body: c.PurchaseIn, response: Response):
    response.headers["Cache-Control"] = "no-store"
    with _visit_session(request, session_id) as session:
        if session.log.customer_id is None:
            raise HTTPException(401, "구매 이력을 저장하려면 고객 로그인이 필요합니다.")
        _refuse_blocked(session)
        if saved := purchases.existing(session.log, body.quote_id):
            return saved
        draft = session.draft
        if (
            not draft
            or draft.status != "CONFIRMED"
            or draft.quote_id != body.quote_id
            or not session.draft_input
            or not session.approval_run_id
        ):
            raise HTTPException(409, "현재 상담에서 승인한 견적을 확인해 주세요.")
        with session.work(Team.quotation, "구매 동의 전 견적 확인") as stage:
            current = _quote(session.draft_input, session, draft.quote_id, draft.created_at, stage)
            if current.model_copy(update={"status": "CONFIRMED"}) != draft:
                raise HTTPException(
                    409, "가격 또는 호환 조건이 바뀌었습니다. 새 견적을 확인해 주세요."
                )
        try:
            return purchases.save(
                session.log,
                draft,
                session.draft_input,
                session.approval_run_id,
                preferences=session.draft_preferences,
            )
        except ReferenceQuoteConflict as exc:
            raise HTTPException(409, str(exc)) from exc


@router.get("/purchases", response_model=list[c.PurchaseOut])
def my_purchases(
    request: Request,
    response: Response,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
):
    customer = session_from_cookie(request, "pc", revalidate=True)
    if not customer:
        raise HTTPException(401, "내 구매 내역을 보려면 로그인해 주세요.")
    response.headers["Cache-Control"] = "no-store"
    try:
        return purchases.history(
            customer.identity.company_id, customer.identity.account_id, offset=offset, limit=limit
        )
    except (MySQLError, OSError) as exc:
        raise HTTPException(503, "구매 내역을 읽지 못했습니다.") from exc


@router.get("/sessions/{session_id}/messages", response_model=list[c.MessageOut])
def messages(request: Request, session_id: str):
    with _visit_session(request, session_id) as session:
        return list(session.messages)


@router.post("/sessions/{session_id}/messages", response_model=c.ReplyOut)
def send_message(request: Request, session_id: str, body: c.MessageIn):
    from app.companies.policy_consultation import lookup_policy
    from app.domains.hardware.pc_consultation import service

    with _operation(
        request, session_id, Team.consultation, "상담 근거 검색 및 답변", gate=True
    ) as (
        session,
        _,
    ):
        if len(session.messages) > 198:
            raise HTTPException(429, "이 상담의 대화 한도에 도달했습니다. 새 상담을 시작해 주세요.")
        if safety.has_profanity(body.text):
            # 모델에 보내지 않고 안내만 남긴다. 설문과 견적 상태는 그대로 둔다.
            session.add_message("user", body.text)
            notice = session.add_message("assistant", safety.PROFANITY_NOTICE)
            return c.ReplyOut(
                text=notice.content, sources=[], messages=list(session.messages), action=None
            )
        current = body.survey or session.survey or session.pending_survey
        preview = current is not None and current != session.survey
        survey = None
        if preview:
            if body.selected or body.cooling:
                session.check_survey(current)
            survey = {**current.model_dump(), "_preview": True}
        elif current:
            survey = session.survey_inputs(current, body.cooling)
        history = session.history()
        policy = lookup_policy(body.text, domain="hardware", company_id=session.log.company_id)
        answer = _call(
            service.chat,
            body.text,
            survey,
            body.selected,
            history,
            {} if preview else session.candidate_explanations,
            **({"previous": session.conditions} if session.conditions is not None else {}),
            **({"store_policy": policy} if policy is not None else {}),
        )
        session.add_message("user", body.text)
        reply = session.add_message("assistant", answer["text"], answer.get("sources", []))
        if "_conditions" in answer:
            if any(
                (session.conditions or {}).get(key) != answer["_conditions"].get(key)
                for key in ("prefer", "exclude")
            ):
                session.candidate_preferences.clear()
            session.conditions = answer["_conditions"]
            session.candidate_explanations.clear()
            session.assessments.clear()
            if session.survey:
                session.pending_survey = session.survey
                session.survey = None
                session.draft = session.draft_input = None
                session.approval_run_id = None
        session.candidate_preferences.update(answer.get("_preferences", ()))
        if answer.get("_preferences"):
            session.candidate_explanations.clear()
            session.assessments.clear()
        return c.ReplyOut(
            text=reply.content,
            sources=reply.sources,
            messages=list(session.messages),
            action=answer.get("action"),
        )


@router.get("/sessions/{session_id}/events", response_model=list[AgentEventOut])
def events(request: Request, session_id: str, after: Annotated[int, Query(ge=0)] = 0):
    return _read_session(request, session_id).log.after(after)


@router.get(
    "/sessions/{session_id}/events/stream",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def stream(request: Request, session_id: str, after: Annotated[int, Query(ge=0)] = 0):
    session = await run_in_threadpool(_read_session, request, session_id)
    last_id = request.headers.get("last-event-id", "0")
    if not last_id.isascii() or not last_id.isdecimal() or len(last_id) > 12:
        raise HTTPException(422, "이벤트 순번이 올바르지 않습니다.")
    cursor = max(after, int(last_id))
    if cursor > len(session.log.events):
        raise HTTPException(409, "요청한 이벤트 순번이 이 상담의 마지막 기록을 초과합니다.")

    async def generate():
        nonlocal cursor
        yield ": connected\n\n"
        idle = 0
        while not await request.is_disconnected():
            try:
                _read_session(request, session_id, revalidate=False)
            except HTTPException:
                break
            batch = session.log.after(cursor)
            if batch:
                for event in batch:
                    yield f"id: {event.seq}\ndata: {event.model_dump_json()}\n\n"
                    cursor = event.seq
                idle = 0
            else:
                await asyncio.sleep(0.25)
                idle += 1
                if idle == 60:
                    yield ": keep-alive\n\n"
                    idle = 0

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
