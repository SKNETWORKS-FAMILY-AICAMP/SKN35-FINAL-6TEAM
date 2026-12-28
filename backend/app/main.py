"""FastAPI entry point for the public parts catalog and PC consultations (single worker)."""

from contextlib import asynccontextmanager, closing

from fastapi import FastAPI
from mysql.connector import Error as MySQLError
from starlette.concurrency import run_in_threadpool

from app import recorder
from app.api import customers
from app.api.customer_auth import CustomerSessions
from app.api.interior_admin import router as interior_admin_router
from app.api.interior_admin_ops import router as interior_admin_ops_router
from app.api.interior_consult import router as interior_consult_router
from app.api.interior_voice import router as interior_voice_router
from app.api.pc_admin import router as pc_admin_router
from app.api.pc_admin_auth import AdminSessions
from app.api.pc_admin_ops import router as pc_admin_ops_router
from app.api.pc_consult import router
from app.api.pc_sessions import GuestSessions
from app.api.voice import router as voice_router
from app.contracts.schemas import HealthOut
from app.db.connection import get_connection
from app.domains.hardware.pc_consultation.parts_db import SHOP_COMPANY_ID


@asynccontextmanager
async def _lifespan(app: FastAPI):
    writer = recorder.create_writer()
    app.state.pc_recorder = writer
    try:
        yield
    finally:
        if writer is not None:
            await run_in_threadpool(writer.close)
        app.state.pc_recorder = None


def create_app() -> FastAPI:
    app = FastAPI(
        title="BUILDWISE PC 상담 API",
        version="0.2.0",
        separate_input_output_schemas=False,
        lifespan=_lifespan,
    )
    app.state.pc_recorder = None
    app.state.pc_sessions = GuestSessions(SHOP_COMPANY_ID)
    app.state.customer_sessions = {
        storefront: CustomerSessions() for storefront in customers.STOREFRONTS
    }
    app.state.pc_admin_sessions = AdminSessions()
    app.state.interior_admin_sessions = AdminSessions()
    app.include_router(router)
    app.include_router(voice_router)
    app.include_router(customers.router)
    app.include_router(interior_consult_router)
    app.include_router(interior_voice_router)
    app.include_router(pc_admin_router)
    app.include_router(interior_admin_router)
    app.include_router(pc_admin_ops_router)
    app.include_router(interior_admin_ops_router)

    @app.get("/api/health", response_model=HealthOut, tags=["system"])
    def health() -> HealthOut:
        try:
            with closing(get_connection()) as connection:
                connection.ping()
        except MySQLError, ValueError, OSError:
            return HealthOut(status="degraded", mode="catalog", database="unreachable")
        return HealthOut(status="ok", mode="catalog", database="ok")

    return app


app = create_app()
