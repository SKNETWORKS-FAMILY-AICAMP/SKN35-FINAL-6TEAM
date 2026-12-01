"""Operations screens for the PC shop administrator: catalog coverage and consultation records.

Uses the same cookie session, write header and no-store responses as the stock routes.
Consultation records exist only while the consultation recorder (app.recorder) is on.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from app import recorder
from app.api.pc_admin import _ADMIN_ERRORS, PREFIX, _AdminRoute, _db_call, _require_admin
from app.contracts import pc_admin_ops as c
from app.domains.hardware.pc_consultation import catalog_health
from app.domains.hardware.pc_consultation.parts_db import SHOP_COMPANY_ID, SHOP_SOURCE
from app.recorder import reads

router = APIRouter(prefix=PREFIX, tags=["PC 관리자 운영"], route_class=_AdminRoute)
NO_STORE = {"Cache-Control": "no-store"}
SessionId = Annotated[
    str, Path(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
]
IncludeTest = Annotated[bool, Query(description="시험 상담도 포함")]


@router.get("/catalog/health", response_model=c.CatalogHealthOut, responses=_ADMIN_ERRORS)
def read_catalog_health(admin: Annotated[tuple, Depends(_require_admin)]):
    identity, _ = admin
    return _db_call(catalog_health.catalog_health, identity.company_id, identity.account_id)


# 경로 순서: /consultations/summary 를 /consultations/{session_id} 보다 먼저 둔다.
@router.get(
    "/consultations/summary", response_model=c.ConsultationSummaryOut, responses=_ADMIN_ERRORS
)
def consultation_summary(
    admin: Annotated[tuple, Depends(_require_admin)], include_test: IncludeTest = False
):
    identity, _ = admin
    data = _db_call(reads.summary, identity.company_id, include_test=include_test)
    return {**data, "recorder": recorder.status()}


def _cursor(value: str | None) -> tuple[datetime, str] | None:
    if not value:
        return None
    try:
        at, session_id = value.split("|", 1)
        return datetime.fromisoformat(at).replace(tzinfo=None), session_id[:36]
    except ValueError as error:
        raise HTTPException(422, "목록 위치 값이 올바르지 않습니다.", headers=NO_STORE) from error


@router.get("/consultations", response_model=c.ConsultationPage, responses=_ADMIN_ERRORS)
def consultation_list(
    admin: Annotated[tuple, Depends(_require_admin)],
    include_test: IncludeTest = False,
    before: Annotated[str | None, Query(max_length=80)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 25,
):
    identity, _ = admin
    return _db_call(
        reads.list_consultations,
        identity.company_id,
        include_test=include_test,
        before=_cursor(before),
        limit=limit,
    )


@router.get(
    "/consultations/{session_id}",
    response_model=c.ConsultationDetailOut,
    responses={**_ADMIN_ERRORS, 404: {"description": "기록된 상담 없음"}},
)
def consultation_detail(session_id: SessionId, admin: Annotated[tuple, Depends(_require_admin)]):
    identity, _ = admin
    data = _db_call(
        reads.consultation,
        identity.company_id,
        session_id,
        shop_source=SHOP_SOURCE,
        shop_company=SHOP_COMPANY_ID,
    )
    if data is None:
        raise HTTPException(404, "기록된 상담을 찾을 수 없습니다.", headers=NO_STORE)
    writer = recorder.current_writer()
    return {
        **data,
        "recorder_gap": bool(writer and writer.has_gap(identity.company_id, session_id)),
    }


@router.get(
    "/consultations/{session_id}/events",
    response_model=list[c.EventRow],
    responses={**_ADMIN_ERRORS, 404: {"description": "기록된 상담 없음"}},
)
def consultation_events(
    session_id: SessionId,
    admin: Annotated[tuple, Depends(_require_admin)],
    after: Annotated[int, Query(ge=0)] = 0,
):
    identity, _ = admin
    events = _db_call(reads.events_after, identity.company_id, session_id, after)
    if events is None:
        raise HTTPException(404, "기록된 상담을 찾을 수 없습니다.", headers=NO_STORE)
    return events
