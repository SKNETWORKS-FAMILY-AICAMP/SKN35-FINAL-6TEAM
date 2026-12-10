"""가구 도메인의 카탈로그·구매 요청 조회. 별도 가구 세션을 요구한다."""

from fastapi import APIRouter, Depends, HTTPException

from app.admin import store
from app.admin.security import current_staff, get_db

router = APIRouter()


@router.get("/api/admin/interior/{kind}")
def records(kind: str, staff=Depends(current_staff), db=Depends(get_db)):
    if store.current_storefront() != "interior":
        raise HTTPException(403, "가구 관리자 로그인이 필요합니다.")
    if kind not in ("catalog", "purchases"):
        raise HTTPException(404, "자료를 찾을 수 없습니다.")
    if store.is_mysql_backend(db):
        query = "SELECT payload FROM admin_interior_records WHERE company_id=? AND storefront='interior' AND kind=? ORDER BY source_id"
        params = (store.current_company_id(), kind)
    else:
        query = "SELECT payload FROM admin_interior_records WHERE kind=? ORDER BY source_id"
        params = (kind,)
    return [
        store.loads(row[0], {})
        for row in db.execute(query, params)
    ]
