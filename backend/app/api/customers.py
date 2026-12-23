"""Signup and cookie sessions for the server's customer storefronts."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from mysql.connector import Error as MySQLError

from app.api import customer_auth as auth
from app.api.pc_admin_auth import SESSION_TTL, LoginRateLimited
from app.contracts import customer as c
from app.db import customer_accounts
from app.domains.hardware.pc_consultation.parts_db import SHOP_COMPANY_ID
from app.domains.interior.admin_inventory import INTERIOR_COMPANY_ID

STOREFRONTS: dict[c.CustomerStorefront, auth.Storefront] = {
    "pc": auth.Storefront(company_id=SHOP_COMPANY_ID, domain="hardware"),
    "interior": auth.Storefront(company_id=INTERIOR_COMPANY_ID, domain="interior"),
}
_COOKIE_PATH = "/api"
_NO_STORE = {"Cache-Control": "no-store"}
_AUTH_ERRORS = {
    401: {"description": "로그인이 필요하거나 아이디·비밀번호가 일치하지 않습니다."},
    404: {"description": "이 판매사를 찾을 수 없습니다."},
    503: {"description": "고객 계정 DB에 연결할 수 없습니다."},
}
_WRITE_ERRORS = {
    **_AUTH_ERRORS,
    403: {"description": "고객 인증 요청 헤더가 필요합니다."},
    429: {"description": "가입 또는 로그인 요청 한도를 초과했습니다."},
}


class _CustomerRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                response = await handler(request)
            except RequestValidationError as error:
                detail = [
                    {key: item[key] for key in ("loc", "msg", "type")} for item in error.errors()
                ]
                raise HTTPException(422, detail, headers=_NO_STORE) from error
            except HTTPException as error:
                error.headers = {**(error.headers or {}), **_NO_STORE}
                raise
            response.headers.update(_NO_STORE)
            return response

        return handle


router = APIRouter(prefix="/api/customers", tags=["고객 계정"], route_class=_CustomerRoute)


def _check_write_request(
    marker: Annotated[str | None, Header(alias="X-Buildwise-Customer-Request")] = None,
) -> None:
    if marker != "1":
        raise HTTPException(403, "고객 로그인 화면에서 다시 요청해 주세요.")


@contextmanager
def _account_operation() -> Iterator[None]:
    try:
        yield
    except auth.InvalidCredentials as error:
        raise HTTPException(422, str(error)) from error
    except auth.DuplicateLogin as error:
        raise HTTPException(409, "이 판매사에 이미 등록된 아이디입니다.") from error
    except auth.StorefrontUnavailable as error:
        raise HTTPException(404, "이 판매사를 찾을 수 없습니다.") from error
    except LoginRateLimited as error:
        raise HTTPException(429, "요청이 많습니다. 잠시 후 다시 시도해 주세요.") from error
    except (MySQLError, OSError, ValueError) as error:
        raise HTTPException(503, "고객 계정 DB에 연결할 수 없습니다.") from error


def _store(request: Request, storefront: c.CustomerStorefront) -> auth.CustomerSessions:
    return request.app.state.customer_sessions[storefront]


def _cookie(storefront: c.CustomerStorefront) -> str:
    return f"bw_customer_{storefront}"


def session_from_cookie(
    request: Request, storefront: c.CustomerStorefront, *, revalidate: bool = False
) -> auth.CustomerSession | None:
    store = _store(request, storefront)
    token = request.cookies.get(_cookie(storefront))
    session = store.get(token)
    if session is None or not revalidate:
        return session
    with _account_operation():
        current = auth.read_current(session)
    if current is None:
        store.revoke(token)
    return current


def _out(session: auth.CustomerSession) -> c.CustomerSessionOut:
    return c.CustomerSessionOut(
        company_id=session.identity.company_id,
        company_name=session.company_name,
        login_id=session.login_id,
    )


def _start_session(
    request: Request,
    response: Response,
    storefront: c.CustomerStorefront,
    session: auth.CustomerSession,
) -> c.CustomerSessionOut:
    store = _store(request, storefront)
    name = _cookie(storefront)
    store.revoke(request.cookies.get(name))
    response.set_cookie(
        name,
        store.create(session),
        path=_COOKIE_PATH,
        max_age=SESSION_TTL,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )
    return _out(session)


def _check_attempt(request: Request, storefront: c.CustomerStorefront, login_id: str) -> None:
    _store(request, storefront).check_attempt(
        request.client.host if request.client else "unknown", login_id
    )


@router.post(
    "/{storefront}/signup",
    response_model=c.CustomerSessionOut,
    status_code=201,
    dependencies=[Depends(_check_write_request)],
    responses={**_WRITE_ERRORS, 409: {"description": "이 판매사에 이미 등록된 아이디입니다."}},
)
def signup(
    request: Request, response: Response, storefront: c.CustomerStorefront, body: c.CustomerSignupIn
) -> c.CustomerSessionOut:
    with _account_operation():
        _check_attempt(request, storefront, body.login_id)
        session = auth.register(STOREFRONTS[storefront], body.login_id, body.password)
    return _start_session(request, response, storefront, session)


@router.post(
    "/{storefront}/session",
    response_model=c.CustomerSessionOut,
    dependencies=[Depends(_check_write_request)],
    responses=_WRITE_ERRORS,
)
def login(
    request: Request, response: Response, storefront: c.CustomerStorefront, body: c.CustomerLoginIn
) -> c.CustomerSessionOut:
    with _account_operation():
        _check_attempt(request, storefront, body.login_id)
        session = auth.authenticate(STOREFRONTS[storefront], body.login_id, body.password)
    if session is None:
        raise HTTPException(401, "아이디 또는 비밀번호를 확인해 주세요.")
    return _start_session(request, response, storefront, session)


@router.get("/{storefront}/session", response_model=c.CustomerSessionOut, responses=_AUTH_ERRORS)
def read_session(request: Request, storefront: c.CustomerStorefront) -> c.CustomerSessionOut:
    session = session_from_cookie(request, storefront, revalidate=True)
    if session is None:
        raise HTTPException(401, "고객 로그인이 필요합니다.")
    return _out(session)


def _signed_in(request: Request, storefront: c.CustomerStorefront) -> auth.CustomerSession:
    session = session_from_cookie(request, storefront, revalidate=True)
    if session is None:
        raise HTTPException(401, "고객 로그인이 필요합니다.")
    return session


@router.get("/{storefront}/profile", response_model=c.CustomerProfileOut, responses=_AUTH_ERRORS)
def read_profile(request: Request, storefront: c.CustomerStorefront) -> c.CustomerProfileOut:
    session = _signed_in(request, storefront)
    with _account_operation():
        joined = customer_accounts.joined_at(session.storefront, session.identity.account_id)
    if joined is None:
        raise HTTPException(401, "고객 로그인이 필요합니다.")
    return c.CustomerProfileOut(
        login_id=session.login_id, company_name=session.company_name, joined_at=joined
    )


@router.get(
    "/{storefront}/consultations",
    response_model=list[c.ConsultationOut],
    responses=_AUTH_ERRORS,
)
def read_consultations(
    request: Request, storefront: c.CustomerStorefront
) -> list[c.ConsultationOut]:
    session = _signed_in(request, storefront)
    with _account_operation():
        rows = customer_accounts.consultations(
            session.storefront, session.identity.account_id, limit=30
        )
    return [
        c.ConsultationOut(
            session_id=session_id,
            status=status,
            created_at=created_at,
            first_message=first and first[:40],
        )
        for session_id, status, created_at, first in rows
    ]


@router.get(
    "/{storefront}/consultations/{session_id}/messages",
    response_model=list[c.ConsultationMessageOut],
    responses=_AUTH_ERRORS,
)
def read_consultation_messages(
    request: Request, storefront: c.CustomerStorefront, session_id: UUID
) -> list[c.ConsultationMessageOut]:
    session = _signed_in(request, storefront)
    with _account_operation():
        rows = customer_accounts.consultation_messages(
            session.storefront, session.identity.account_id, str(session_id)
        )
    if rows is None:
        raise HTTPException(404, "상담을 찾을 수 없습니다.")
    return [
        c.ConsultationMessageOut(role=role, content=content, created_at=created_at)
        for role, content, created_at in rows
    ]


@router.delete(
    "/{storefront}/session",
    status_code=204,
    dependencies=[Depends(_check_write_request)],
    responses={403: _WRITE_ERRORS[403]},
)
def logout(request: Request, response: Response, storefront: c.CustomerStorefront) -> None:
    name = _cookie(storefront)
    _store(request, storefront).revoke(request.cookies.get(name))
    response.delete_cookie(
        name,
        path=_COOKIE_PATH,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )
