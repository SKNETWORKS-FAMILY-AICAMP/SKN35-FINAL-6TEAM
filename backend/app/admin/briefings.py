"""센터장 브리핑 보관: 업무 시작, 업무 종료, 관리자 요청 (2026-12-23 사용자 결정).

브리핑은 보는 사람마다 따로 남는다(ref_id = 로그인한 사람). 업무 시각을 각자 정하기 때문이다.
새 표를 만들지 않고 어드민 이벤트 기록(admin_events)에 글 그대로 남긴다. 그래서 어제 브리핑을 열면
어제 본 숫자가 그대로 나온다. 정해진 시각에 저절로 도는 작업은 없고, 그 시간대에 그 사람이
기업 홈이나 센터장 화면을 처음 열 때 한 번 만든다.
"""

import logging

from app.admin import events, store

log = logging.getLogger(__name__)

EVENT_TYPE = events.BRIEFING_TYPE
TITLE = {"morning": "업무 시작 브리핑", "evening": "업무 종료 브리핑", "request": "요청 브리핑"}
_SELECT = f"""SELECT seq AS briefing_id, ref_kind AS kind, message AS text, occurred_at AS at, actor AS made_by
              FROM admin_events WHERE type = '{EVENT_TYPE}' AND ref_id = ?"""


def _titled(row: dict | None) -> dict | None:
    return row and row | {"title": TITLE[row["kind"]]}


def recent(db, owner: int, limit: int = 60) -> list[dict]:
    found = store.rows(db.execute(f"{_SELECT} ORDER BY seq DESC LIMIT ?", (owner, limit)))
    return [_titled(row) for row in found]


def _in_shift(db, owner: int, kind: str, since: str) -> dict | None:
    return store.row(
        db.execute(
            f"{_SELECT} AND ref_kind = ? AND occurred_at >= ? ORDER BY seq LIMIT 1",
            (owner, kind, since),
        )
    )


def _append(db, owner: int, kind: str, text: str, made_by: str) -> int:
    return events.append(db, EVENT_TYPE, text, actor=made_by, ref_kind=kind, ref_id=owner)["seq"]


def save(db, owner: int, kind: str, text: str, made_by: str) -> dict:
    with store.transaction(db):
        seq = _append(db, owner, kind, text, made_by)
    return _titled(store.row(db.execute(f"{_SELECT} AND seq = ?", (owner, seq))))


def ensure(db, owner: int, kind: str, since: str, text: str) -> None:
    """이번 업무 시간에 이 브리핑이 없으면 하나 남긴다. 저장하지 못해도 화면은 열려야 한다."""
    if _in_shift(db, owner, kind, since):
        return
    try:
        with store.transaction(db):
            if not _in_shift(db, owner, kind, since):  # 두 화면이 함께 열려도 한 번만
                _append(db, owner, kind, text, "센터장")
    except Exception:
        log.warning("브리핑을 저장하지 못했습니다", exc_info=True)
