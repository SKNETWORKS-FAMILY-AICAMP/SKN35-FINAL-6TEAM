"""Operations screens for the furniture catalog administrator: catalog coverage."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api import pc_admin_auth as auth
from app.api.interior_admin import _SESSION_ERRORS, PREFIX, _require_inventory_admin
from app.api.pc_admin import _AdminRoute, _db_call
from app.contracts.pc_admin_ops import CatalogHealthOut
from app.domains.interior import catalog_health

router = APIRouter(prefix=PREFIX, tags=["가구 관리자 운영"], route_class=_AdminRoute)


@router.get("/catalog/health", response_model=CatalogHealthOut, responses=_SESSION_ERRORS)
def read_catalog_health(
    identity: Annotated[auth.AdminIdentity, Depends(_require_inventory_admin)],
):
    return _db_call(catalog_health.catalog_health, identity.company_id, identity.account_id)
