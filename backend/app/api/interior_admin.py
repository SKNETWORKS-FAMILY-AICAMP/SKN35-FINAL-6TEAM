"""Authenticated sessions and stock controls for the furniture catalog administrator."""

from contextlib import closing
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.security import APIKeyCookie

from app.api import pc_admin_auth as auth
from app.api.pc_admin import _AdminRoute, _db_call, _part_number, _read_current_admin
from app.contracts.interior_admin import InteriorAdminSessionOut
from app.contracts.pc_inventory import (
    PartId,
    PcAdminLoginIn,
    PcStockPage,
    PcStockPart,
    PcStockUpdate,
)
from app.db.connection import get_connection
from app.domains.interior import admin_inventory
from app.domains.interior.admin_inventory import INTERIOR_COMPANY_ID

PREFIX = "/api/interior-admin"
COOKIE = "bw_interior_admin"
router = APIRouter(prefix=PREFIX, tags=["가구 카탈로그 관리"], route_class=_AdminRoute)
admin_cookie = APIKeyCookie(name=COOKIE, scheme_name="InteriorAdminCookie", auto_error=False)
_SESSION_ERRORS = {
    401: {"description": "가구 관리자 로그인 필요 또는 세션 만료"},
    403: {"description": "가구 관리자 권한 없음 또는 쓰기 요청 헤더 누락"},
    503: {"description": "관리자 DB 연결 실패"},
}


def _find_account(login_id: str) -> tuple[int, str, str] | None:
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT a.account_id,a.role,a.password_hash FROM buildwise_interior.accounts a "
            "JOIN buildwise_interior.companies c ON c.company_id=a.company_id "
            "WHERE a.company_id=%s AND a.login_id=%s AND CAST(c.domain_id AS BINARY)='interior'",
            (INTERIOR_COMPANY_ID, login_id),
        )
        return cursor.fetchone()


def _read_admin(identity: auth.AdminIdentity) -> InteriorAdminSessionOut | None:
    if identity.company_id != INTERIOR_COMPANY_ID:
        return None
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.name, (SELECT COUNT(*) FROM buildwise_interior.catalog_items i "
            "WHERE i.company_id=c.company_id),a.login_id,a.password_hash "
            "FROM buildwise_interior.accounts a "
            "JOIN buildwise_interior.companies c ON c.company_id=a.company_id "
            "WHERE a.company_id=%s AND a.account_id=%s AND CAST(a.role AS BINARY)='admin' "
            "AND CAST(c.domain_id AS BINARY)='interior'",
            (identity.company_id, identity.account_id),
        )
        row = cursor.fetchone()
    if row is None:
        return None
    company_name, catalog_item_count, login_id, password_hash = row
    auth.require_current_credentials(identity, login_id, password_hash)
    return InteriorAdminSessionOut(
        company_id=identity.company_id,
        company_name=company_name,
        catalog_item_count=catalog_item_count,
    )


def _read_inventory_admin(identity: auth.AdminIdentity) -> bool:
    current = admin_inventory.read_admin_credentials(identity.company_id, identity.account_id)
    if current is None:
        return False
    auth.require_current_credentials(identity, *current)
    return True


def _check_write_request(
    marker: Annotated[str | None, Header(alias="X-Interior-Admin-Request")] = None,
):
    if marker != "1":
        raise HTTPException(403, "가구 관리자 화면에서 다시 요청해 주세요.")


def _session_store(request: Request) -> auth.AdminSessions:
    return request.app.state.interior_admin_sessions


def _require_identity(
    request: Request, token: Annotated[str | None, Depends(admin_cookie)]
) -> auth.AdminIdentity:
    identity = _session_store(request).get(token)
    if identity is None:
        raise HTTPException(401, "가구 관리자 로그인이 필요합니다.")
    return identity


def _reject_revoked_session(request: Request) -> NoReturn:
    _session_store(request).revoke(request.cookies.get(COOKIE))
    raise HTTPException(403, "이 기업의 가구 카탈로그 관리 권한이 없습니다.")


def _require_admin(
    request: Request, identity: Annotated[auth.AdminIdentity, Depends(_require_identity)]
) -> InteriorAdminSessionOut:
    session = _read_current_admin(
        _read_admin, identity, _session_store(request), request.cookies.get(COOKIE)
    )
    if session is None:
        _reject_revoked_session(request)
    return session


def _require_inventory_admin(
    request: Request, identity: Annotated[auth.AdminIdentity, Depends(_require_identity)]
) -> auth.AdminIdentity:
    if not _read_current_admin(
        _read_inventory_admin, identity, _session_store(request), request.cookies.get(COOKIE)
    ):
        _reject_revoked_session(request)
    return identity


@router.post(
    "/session",
    response_model=InteriorAdminSessionOut,
    dependencies=[Depends(_check_write_request)],
    responses={**_SESSION_ERRORS, 429: {"description": "관리자 로그인 요청 한도 초과"}},
)
def login(request: Request, response: Response, body: PcAdminLoginIn):
    store = _session_store(request)
    try:
        store.check_attempt(request.client.host if request.client else "unknown", body.login_id)
        identity = _db_call(
            auth.authenticate_account,
            body.login_id,
            body.password,
            company_id=INTERIOR_COMPANY_ID,
            find_account=_find_account,
        )
    except auth.LoginRateLimited as error:
        raise HTTPException(429, "로그인 요청이 많습니다. 잠시 후 다시 시도해 주세요.") from error
    except auth.AdminRequired as error:
        raise HTTPException(403, "가구 카탈로그 관리 권한이 없습니다.") from error
    if identity is None:
        raise HTTPException(401, "아이디 또는 비밀번호를 확인해 주세요.")

    token = request.cookies.get(COOKIE)
    session = _read_current_admin(_read_admin, identity, store, token)
    if session is None:
        raise HTTPException(403, "가구 카탈로그 관리 권한이 없습니다.")
    store.revoke(token)
    response.set_cookie(
        COOKIE,
        store.create(identity),
        max_age=auth.SESSION_TTL,
        path=PREFIX,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )
    return session


@router.get("/session", response_model=InteriorAdminSessionOut, responses=_SESSION_ERRORS)
def session(admin: Annotated[InteriorAdminSessionOut, Depends(_require_admin)]):
    return admin


@router.delete("/session", status_code=204, dependencies=[Depends(_check_write_request)])
def logout(
    request: Request, response: Response, token: Annotated[str | None, Depends(admin_cookie)]
):
    _session_store(request).revoke(token)
    response.delete_cookie(COOKIE, path=PREFIX, httponly=True, samesite="strict")


@router.get("/items", response_model=PcStockPage, responses=_SESSION_ERRORS)
def items(
    identity: Annotated[auth.AdminIdentity, Depends(_require_inventory_admin)],
    query: Annotated[str, Query(max_length=150)] = "",
    after: Annotated[PartId | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    return _db_call(
        admin_inventory.list_stock,
        identity.company_id,
        identity.account_id,
        query=query.strip(),
        after=_part_number(after) if after is not None else 0,
        limit=limit,
    )


@router.patch(
    "/items/{part_id}/stock",
    response_model=PcStockPart,
    dependencies=[Depends(_check_write_request)],
    responses={
        **_SESSION_ERRORS,
        404: {"description": "해당 기업에서 관리할 수 있는 상품 없음"},
        409: {"description": "저장 전 재고가 변경됨"},
    },
)
def update_stock(
    part_id: PartId,
    body: PcStockUpdate,
    identity: Annotated[auth.AdminIdentity, Depends(_require_inventory_admin)],
):
    try:
        result = _db_call(
            admin_inventory.set_stock,
            identity.company_id,
            identity.account_id,
            _part_number(part_id),
            stock_quantity=body.stock_quantity,
            expected_stock_quantity=body.expected_stock_quantity,
        )
    except admin_inventory.StockConflict as error:
        raise HTTPException(
            409, "다른 곳에서 수량이 변경됐습니다. 최신 재고를 다시 조회해 주세요."
        ) from error
    if result is None:
        raise HTTPException(404, "관리할 수 있는 상품을 찾을 수 없습니다.")
    return result
