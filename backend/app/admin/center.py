"""센터장: 사람(최종 결정자)과 대화하는 창구 (2026-12-03 사용자 결정).

- 부서(상담·클레임, 판매·고객관리, 재고, 서류·경영)마다 DB에서 사실을 모으는 일은 코드가 한다(토큰 0).
- 어느 부서를 볼지도 코드(낱말 규칙)가 정한다. 무엇을 가져왔는지는 trace 로 돌려줘 화면 원형에서 해설한다.
- 답 문장만 LLM(OpenAI 키가 있을 때)이 만든다. 키가 없거나 실패하면 모은 사실로 로컬 문장을 만든다.
- 받은 사실 밖의 숫자·법 해석을 지어내지 않는다. 법 문제는 '추천'까지만 한다.
"""

import logging
import re
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.admin import llm, store
from app.admin.security import current_staff, get_db
from app.admin.service import _CONSULTS, _iso, kst_day_start
from app.admin.team_tables import CONSULTATION_STATUS_SQL

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin/center")

KST = timedelta(hours=9)
WORK_START = 9  # 출근 시각(시). 설정 화면은 아직 없음.
WORK_END = 18  # 퇴근 시각(시). 퇴근 1시간 전부터 '하루 브리핑'.


def ai_enabled() -> bool:
    """센터장 대화의 AI 답변은 기본 꺼짐(2026-12-03 사용자 결정: "당분간 끄기", 과금 방지).
    .env 에 BUILDWISE_CENTER_AI=1 을 넣을 때만 OpenAI 키가 있으면 AI 문장을 쓴다."""
    return (llm.settings().get("BUILDWISE_CENTER_AI") or "").strip() == "1"


DEPTS = {
    "cs": "상담·클레임",
    "sales": "판매·고객관리",
    "stock": "재고",
    "doc": "서류·경영",
}
_ROUTES = {
    "cs": r"상담|클레임|불만|비속어|욕|차단|고객|이슈|문의|환불|반품|교환",
    "sales": r"판매|매출|결제|견적|통계|팔린|주문|신상품|상품",
    "stock": r"재고|품절|입고|발주|부족|수량|거래처",
    "doc": r"서류|법|소비자|통신판매|계약|세금|영수증|규정|사규|경영|정책",
}


def _one(db, sql: str, *args):
    return db.execute(sql, args).fetchone()[0]


# ---------- 부서별 사실 모으기 (코드, 토큰 0) ----------


def _cs(db) -> tuple[dict, str]:
    today, yesterday = _iso(kst_day_start()), _iso(kst_day_start(1))
    facts = {
        "어제 상담": _one(
            db,
            "SELECT COUNT(*) FROM consultations WHERE created_at >= ? AND created_at < ?",
            yesterday,
            today,
        ),
        "진행 중 상담": _one(
            db, f"SELECT COUNT(*) FROM {_CONSULTS} WHERE {CONSULTATION_STATUS_SQL} = 'IN_PROGRESS'"
        ),
        "처리 전 이슈": _one(db, "SELECT COUNT(*) FROM admin_tickets WHERE status != 'DONE'"),
        "급한 이슈": _one(
            db,
            "SELECT COUNT(*) FROM admin_tickets WHERE status != 'DONE' AND priority IN ('HIGH','URGENT')",
        ),
        "클레임": _one(
            db, "SELECT COUNT(*) FROM admin_tickets WHERE status != 'DONE' AND type = 'CLAIM'"
        ),
        "비속어 검토 대기": _one(
            db, "SELECT COUNT(*) FROM admin_abuse_flags WHERE status IN ('OPEN','REQUESTED')"
        ),
        "차단 중 고객": _one(
            db, "SELECT COUNT(*) FROM admin_user_blocks WHERE unblocked_at IS NULL"
        ),
    }
    facts["최근 상담 요약"] = [
        r["customer_request"][:80]
        for r in store.rows(
            db.execute(
                "SELECT customer_request FROM admin_handoffs ORDER BY handoff_id DESC LIMIT 3"
            )
        )
    ]
    note = f"이슈 {facts['처리 전 이슈']}건·비속어 {facts['비속어 검토 대기']}건을 가져왔습니다"
    return facts, note


def _sales(db) -> tuple[dict, str]:
    today, yesterday = _iso(kst_day_start()), _iso(kst_day_start(1))
    paid = "SELECT COUNT(*), COALESCE(SUM(total_amount), 0) FROM quotes WHERE paid_at >= ? AND paid_at < ?"
    t_count, t_sum = db.execute(paid, (today, "9999")).fetchone()
    y_count, y_sum = db.execute(paid, (yesterday, today)).fetchone()
    facts = {
        "오늘 결제": t_count,
        "오늘 매출(원)": int(t_sum),
        "어제 결제": y_count,
        "어제 매출(원)": int(y_sum),
        "합계 불일치로 멈춘 견적": _one(
            db,
            "SELECT COUNT(*) FROM admin_work_runs WHERE procedure = 'S1' AND status = 'ESCALATED'",
        ),
        "최근 30일 많이 팔린 부품": [
            f"{r['name']} {r['sold']}개"
            for r in store.rows(
                db.execute(
                    """SELECT qi.part_name_snapshot AS name, SUM(qi.quantity) AS sold
                       FROM quote_items qi JOIN quotes q ON q.quote_id = qi.quote_id
                       WHERE q.paid_at >= ? GROUP BY qi.part_name_snapshot ORDER BY sold DESC LIMIT 3""",
                    (_iso(kst_day_start(29)),),
                )
            )
        ],
    }
    return facts, f"오늘 결제 {t_count}건·어제 {y_count}건을 가져왔습니다"


def _stock(db) -> tuple[dict, str]:
    items = store.rows(
        db.execute(
            """SELECT i.part_id, COALESCE(p.name, '부품 ' || i.part_id) AS name, i.safety_stock,
                      (SELECT COALESCE(SUM(m.delta), 0) FROM admin_stock_moves m WHERE m.part_id = i.part_id) AS on_hand
               FROM admin_stock_items i LEFT JOIN parts p ON p.part_id = i.part_id"""
        )
    )
    short = [i for i in items if i["on_hand"] < i["safety_stock"]]
    facts = {
        "관리 중 부품": len(items),
        "부족 부품": len(short),
        "품절 부품": sum(1 for i in items if i["on_hand"] <= 0),
        "부족 부품 이름": [f"{i['name']}(남음 {i['on_hand']})" for i in short[:3]],
        "승인 대기 발주서": _one(
            db,
            "SELECT COUNT(*) FROM admin_outputs WHERE kind = 'PURCHASE_ORDER' AND status = 'DRAFT'",
        ),
    }
    return facts, f"부족 {len(short)}종·승인 대기 발주 {facts['승인 대기 발주서']}건을 가져왔습니다"


def _doc(db) -> tuple[dict, str]:
    facts = {
        "등록된 정책·규정 문서": _one(db, "SELECT COUNT(*) FROM admin_documents"),
        "준비 중": "법령 점검·서류함(거래처 서류 올리기)은 아직 없습니다",
    }
    return (
        facts,
        f"정책 문서 {facts['등록된 정책·규정 문서']}건을 확인했습니다(법령 점검은 준비 중)",
    )


COLLECT = {"cs": _cs, "sales": _sales, "stock": _stock, "doc": _doc}


def _approvals(db) -> dict:
    return {
        "발주 승인 대기": _one(
            db,
            "SELECT COUNT(*) FROM admin_work_runs WHERE procedure = 'S1' AND status = 'WAITING_APPROVAL'",
        ),
        "사람 확인 필요": _one(
            db,
            "SELECT COUNT(*) FROM admin_work_runs WHERE procedure = 'S1' AND status = 'ESCALATED'",
        ),
        "비속어 차단 확인": _one(
            db, "SELECT COUNT(*) FROM admin_abuse_flags WHERE status IN ('OPEN','REQUESTED')"
        ),
    }


def pick_departments(message: str) -> list[str]:
    """질문 낱말로 볼 부서를 고른다. 아무것도 안 걸리면 전체."""
    chosen = [key for key, pattern in _ROUTES.items() if re.search(pattern, message)]
    return chosen or list(DEPTS)


def gather(db, keys: list[str]) -> tuple[dict, list[dict]]:
    facts: dict = {}
    trace = [
        {"node": "center", "who": "센터장", "text": f"{len(keys)}개 부서에 자료를 요청했습니다"}
    ]
    for key in keys:
        part, note = COLLECT[key](db)
        facts[DEPTS[key]] = part
        trace.append({"node": key, "who": DEPTS[key], "text": note})
    facts["사람 결정 대기"] = _approvals(db)
    return facts, trace


# ---------- 답 만들기 ----------


def _won(value: int) -> str:
    return f"{value:,}원"


def _local_reply(facts: dict) -> str:
    """LLM 없이 모은 사실만으로 짧게 쓴다."""
    lines = []
    if cs := facts.get("상담·클레임"):
        lines.append(
            f"상담·클레임: 어제 상담 {cs['어제 상담']}건, 처리 전 이슈 {cs['처리 전 이슈']}건"
            f"(급함 {cs['급한 이슈']}·클레임 {cs['클레임']}), 비속어 검토 {cs['비속어 검토 대기']}건."
        )
    if sa := facts.get("판매·고객관리"):
        lines.append(
            f"판매·고객관리: 오늘 결제 {sa['오늘 결제']}건 {_won(sa['오늘 매출(원)'])}, "
            f"어제 {sa['어제 결제']}건 {_won(sa['어제 매출(원)'])}. 합계가 안 맞아 멈춘 견적 {sa['합계 불일치로 멈춘 견적']}건."
        )
    if st := facts.get("재고"):
        names = ", ".join(st["부족 부품 이름"]) or "없음"
        lines.append(
            f"재고: 부족 {st['부족 부품']}종({names}), 승인 대기 발주서 {st['승인 대기 발주서']}건."
        )
    if dc := facts.get("서류·경영"):
        lines.append(f"서류·경영: 정책 문서 {dc['등록된 정책·규정 문서']}건. {dc['준비 중']}.")
    wait = facts["사람 결정 대기"]
    total = sum(wait.values())
    lines.append(
        f"관리자님이 정하실 일 {total}건: 발주 승인 {wait['발주 승인 대기']} · 확인 {wait['사람 확인 필요']} · 차단 확인 {wait['비속어 차단 확인']}."
        if total
        else "지금 관리자님이 정하실 일은 없습니다."
    )
    return "\n".join(lines)


CHAT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"reply": {"type": "string"}},
    "required": ["reply"],
}

CHAT_INSTRUCTIONS = """너는 온라인 판매 회사의 'AI 센터장'이다. 최종 결정은 사람(판매자, '관리자님')이 하고,
너는 상담·클레임, 판매·고객관리, 재고, 서류·경영 부서 AI를 감독하며 관리자님이 편하게 결정하도록 돕는 2인자다.
규칙:
- facts 로 받은 숫자와 사실만 쓴다. 없는 숫자·사람·회사·법조문을 지어내지 않는다. 모르면 '아직 자료가 없습니다'라고 한다.
- 법 문제는 판결처럼 단정하지 않고 '할 수 있는 조치'를 추천만 한다. 전문가 확인을 권한다.
- 발주 확정·고객 차단·보상처럼 되돌리기 어려운 일은 사람이 정한다고 안내하고 해당 메뉴(승인함, 상담·이슈 등)를 알려 준다.
- 한국어 존댓말, 6문장 이내, 쉬운 말. 목록이 필요하면 줄바꿈과 '-'를 쓴다."""


def answer(db, message: str, history: list[dict]) -> dict:
    keys = pick_departments(message)
    facts, trace = gather(db, keys)
    by = "local-rules"
    reply = None
    if ai_enabled() and llm.provider() == "openai":
        try:
            result, by = llm.structured(
                "center_reply",
                CHAT_INSTRUCTIONS,
                {"question": message, "recent_chat": history[-6:], "facts": facts},
                CHAT_SCHEMA,
                max_tokens=900,
            )
            reply = result["reply"].strip()
        except llm.AgentModelError as error:
            log.warning("센터장 OpenAI 실패, 로컬 문장 사용: %s", error)
            by = "local-rules"
    if not reply:
        reply = _local_reply(facts)
    trace.append(
        {
            "node": "center",
            "who": "센터장",
            "text": "모은 자료로 답을 정리했습니다"
            + (" (AI 문장)" if by != "local-rules" else " (규칙 문장)"),
        }
    )
    return {"reply": reply, "by": by, "departments": keys, "trace": trace}


def briefing_kind(now: datetime | None = None) -> str:
    hour = ((now or datetime.now(UTC)) + KST).hour
    return "evening" if hour >= WORK_END - 1 else "morning"


def briefing(db) -> dict:
    """출근: 전날 상담 중심 / 퇴근 1시간 전부터: 오늘 하루. 코드로만 만든다(토큰 0)."""
    kind = briefing_kind()
    facts, trace = gather(db, list(DEPTS))
    title = "퇴근 전 하루 브리핑" if kind == "evening" else "출근 브리핑"
    return {
        "kind": kind,
        "title": title,
        "text": _local_reply(facts),
        "facts": facts,
        "trace": trace,
        "work_hours": f"{WORK_START:02d}:00~{WORK_END:02d}:00",
    }


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    history: list[dict] = Field(default_factory=list, max_length=20)


@router.get("/briefing")
def get_briefing(staff=Depends(current_staff), db=Depends(get_db)):
    return briefing(db)


@router.post("/chat")
def post_chat(body: ChatIn, staff=Depends(current_staff), db=Depends(get_db)):
    history = [
        {"role": str(h.get("role"))[:10], "text": str(h.get("text"))[:400]} for h in body.history
    ]
    return answer(db, body.message.strip(), history)
