"""Authenticated stock management for the PC storefront."""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from fastapi.security import APIKeyCookie
from mysql.connector import Error as MySQLError

from app.api import pc_admin_auth as auth
from app.contracts import pc_inventory as c
from app.domains.hardware.pc_consultation import inventory

PREFIX = "/api/pc-admin"
COOKIE = "bw_pc_admin"
_ADMIN_ERRORS = {
    401: {"description": "관리자 로그인 필요 또는 세션 만료"},
    403: {"description": "관리자 권한 없음 또는 쓰기 요청 헤더 누락"},
    503: {"description": "관리자 DB 연결 실패"},
}


class _AdminRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                response = await handler(request)
            except RequestValidationError as error:
                detail = [
                    {key: item[key] for key in ("loc", "msg", "type")} for item in error.errors()
                ]
                # FastAPI normally echoes the submitted input, which can include a password.
                raise HTTPException(422, detail, headers={"Cache-Control": "no-store"}) from error
            response.headers["Cache-Control"] = "no-store"
            return response

        return handle


router = APIRouter(prefix=PREFIX, tags=["PC 재고 관리"], route_class=_AdminRoute)
admin_cookie = APIKeyCookie(name=COOKIE, scheme_name="PcAdminCookie", auto_error=False)


def _db_call(function: Callable, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except (MySQLError, OSError, ValueError) as error:
        raise HTTPException(503, "관리자 DB에 연결할 수 없습니다.") from error


def _read_current_admin(
    function: Callable,
    identity: auth.AdminIdentity,
    store: auth.AdminSessions,
    token: str | None,
):
    try:
        return _db_call(function, identity)
    except auth.AdminCredentialsChanged as error:
        store.revoke(token)
        raise HTTPException(
            401,
            "관리자 계정 정보가 변경되었습니다. 다시 로그인해 주세요.",
            headers={"Cache-Control": "no-store"},
        ) from error


def _check_write_request(
    marker: Annotated[str | None, Header(alias="X-PC-Admin-Request")] = None,
):
    if marker != "1":
        raise HTTPException(403, "재고 관리 화면에서 다시 요청해 주세요.")


def _session_store(request: Request) -> auth.AdminSessions:
    return request.app.state.pc_admin_sessions


def _require_admin(request: Request, token: Annotated[str | None, Depends(admin_cookie)]):
    store = _session_store(request)
    identity = store.get(token)
    if identity is None:
        raise HTTPException(401, "관리자 로그인이 필요합니다.")
    company_name = _read_current_admin(auth.read_admin, identity, store, token)
    if company_name is None:
        store.revoke(token)
        raise HTTPException(403, "이 기업의 재고 관리 권한이 없습니다.")
    return identity, company_name


def _session_out(identity: auth.AdminIdentity, company_name: str) -> c.PcAdminSessionOut:
    return c.PcAdminSessionOut(company_id=identity.company_id, company_name=company_name)


def _part_number(value: str) -> int:
    number = int(value)
    if number > c.MAX_PART_ID:
        raise HTTPException(422, "부품 ID가 유효 범위를 벗어났습니다.")
    return number


@router.post(
    "/session",
    response_model=c.PcAdminSessionOut,
    dependencies=[Depends(_check_write_request)],
    responses={**_ADMIN_ERRORS, 429: {"description": "관리자 로그인 요청 한도 초과"}},
)
def login(request: Request, response: Response, body: c.PcAdminLoginIn):
    store = _session_store(request)
    try:
        store.check_attempt(request.client.host if request.client else "unknown", body.login_id)
        identity = _db_call(auth.authenticate, body.login_id, body.password)
    except auth.LoginRateLimited as error:
        raise HTTPException(429, "로그인 요청이 많습니다. 잠시 후 다시 시도해 주세요.") from error
    except auth.AdminRequired as error:
        raise HTTPException(403, "재고 관리 권한이 없습니다.") from error
    if identity is None:
        raise HTTPException(401, "아이디 또는 비밀번호를 확인해 주세요.")

    token = request.cookies.get(COOKIE)
    company_name = _read_current_admin(auth.read_admin, identity, store, token)
    if company_name is None:
        raise HTTPException(403, "재고 관리 권한이 없습니다.")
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
    return _session_out(identity, company_name)


@router.get("/session", response_model=c.PcAdminSessionOut, responses=_ADMIN_ERRORS)
def session(admin: Annotated[tuple, Depends(_require_admin)]):
    return _session_out(*admin)


@router.delete("/session", status_code=204, dependencies=[Depends(_check_write_request)])
def logout(
    request: Request, response: Response, token: Annotated[str | None, Depends(admin_cookie)]
):
    _session_store(request).revoke(token)
    response.delete_cookie(COOKIE, path=PREFIX, httponly=True, samesite="strict")


@router.get("/parts", response_model=c.PcStockPage, responses=_ADMIN_ERRORS)
def parts(
    admin: Annotated[tuple, Depends(_require_admin)],
    query: Annotated[str, Query(max_length=150)] = "",
    after: Annotated[c.PartId | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    identity, _ = admin
    return _db_call(
        inventory.list_stock,
        identity.company_id,
        identity.account_id,
        query=query.strip(),
        after=_part_number(after) if after is not None else 0,
        limit=limit,
    )


@router.patch(
    "/parts/{part_id}/stock",
    response_model=c.PcStockPart,
    dependencies=[Depends(_check_write_request)],
    responses={
        **_ADMIN_ERRORS,
        404: {"description": "해당 기업에서 관리할 수 있는 부품 없음"},
        409: {"description": "저장 전 재고가 변경됨"},
    },
)
def update_stock(
    part_id: c.PartId,
    body: c.PcStockUpdate,
    admin: Annotated[tuple, Depends(_require_admin)],
):
    identity, _ = admin
    try:
        result = _db_call(
            inventory.set_stock,
            identity.company_id,
            identity.account_id,
            _part_number(part_id),
            stock_quantity=body.stock_quantity,
            expected_stock_quantity=body.expected_stock_quantity,
        )
    except inventory.StockConflict as error:
        raise HTTPException(
            409, "다른 곳에서 수량이 변경됐습니다. 최신 재고를 다시 조회해 주세요."
        ) from error
    if result is None:
        raise HTTPException(404, "관리할 수 있는 부품을 찾을 수 없습니다.")
    return result
