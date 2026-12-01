"""Operations screens for the PC shop administrator: catalog coverage and consultation records.

Uses the same cookie session, write header and no-store responses as the stock routes.
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.pc_admin import _ADMIN_ERRORS, PREFIX, _AdminRoute, _db_call, _require_admin
from app.contracts import pc_admin_ops as c
from app.domains.hardware.pc_consultation import catalog_health

router = APIRouter(prefix=PREFIX, tags=["PC 관리자 운영"], route_class=_AdminRoute)


@router.get("/catalog/health", response_model=c.CatalogHealthOut, responses=_ADMIN_ERRORS)
def read_catalog_health(admin: Annotated[tuple, Depends(_require_admin)]):
    identity, _ = admin
    return _db_call(catalog_health.catalog_health, identity.company_id, identity.account_id)
