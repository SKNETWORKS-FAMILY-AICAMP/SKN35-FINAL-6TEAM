"""어드민까지 붙인 로컬 실행 진입점.

팀 파일 app/main.py 는 수정하지 않고, 같은 앱에 어드민 라우터만 더한다(서버 1개 원칙 유지).
    cd backend
    .venv/Scripts/python -m uvicorn app.admin.server:app --port 8000
"""

from app.admin import store
from app.admin.routes import router
from app.admin.work import api as work_api
from app.admin.work import audit
from app.admin.work import views as work_views
from app.main import create_app


def build():
    application = create_app()
    application.include_router(router, tags=["admin"])
    application.include_router(work_api.router, tags=["admin-work"])
    application.include_router(work_views.router, tags=["admin-work"])
    connection = store.connect()
    try:
        store.init_schema(connection)
        audit.init_schema(connection)
    finally:
        connection.close()
    return application


app = build()
