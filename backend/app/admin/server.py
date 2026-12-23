"""어드민까지 붙인 로컬 실행 진입점.

팀 파일 app/main.py 는 수정하지 않고, 같은 앱에 어드민 라우터만 더한다(서버 1개 원칙 유지).
    cd backend
    .venv/Scripts/python -m uvicorn app.admin.server:app --port 8000
"""

import asyncio
import os
from contextlib import asynccontextmanager, suppress

from app.admin import agent_api, center, interior_views, store, team_mode
from app.admin.intake import poller
from app.admin.routes import router
from app.admin.work import api as work_api
from app.admin.work import audit
from app.admin.work import views as work_views
from app.main import create_app


def build():
    application = create_app()
    original_lifespan = application.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app):
        async with original_lifespan(app):
            connection = store.connect()
            try:
                store.init_schema(connection)
                audit.init_schema(connection)
            finally:
                connection.close()
            task = (
                asyncio.create_task(poller.run())
                if os.environ.get("ADMIN_INTAKE_POLL", "1").strip() != "0"
                else None
            )
            try:
                yield
            finally:
                if task is not None:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task

    application.router.lifespan_context = lifespan

    @application.middleware("http")
    async def pick_data_mode(request, call_next):
        # 시연(demo)은 더미 DB, 팀 관리자 로그인(team)은 팀 TiDB 를 읽어 채운 DB (team_mode.py)
        domain = request.headers.get("X-Buildwise-Storefront") or request.query_params.get(
            "storefront", "pc"
        )
        if request.url.path.startswith("/api/interior-admin/"):
            domain = "interior"
        store.set_storefront(domain)
        # 데이터 모드는 인증된 팀 세션 쿠키와 로그인 진입 경로만으로 정한다.
        # 헤더·쿼리는 브라우저에서 임의로 보낼 수 있으므로 권한으로 사용하지 않는다.
        store.set_mode(team_mode.mode_for_request(request.url.path, request.cookies))
        return await call_next(request)

    application.include_router(interior_views.router)
    application.include_router(team_mode.router, tags=["admin-team"])
    application.include_router(router, tags=["admin"])
    application.include_router(center.router, tags=["admin-center"])
    application.include_router(work_api.router, tags=["admin-work"])
    application.include_router(work_views.router, tags=["admin-work"])
    application.include_router(agent_api.router, tags=["admin-agent"])
    return application


app = build()
