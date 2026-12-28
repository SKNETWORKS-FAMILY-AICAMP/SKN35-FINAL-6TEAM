"""상담·클레임 요약·고객센터 상담·클레임 분류 (기획서 B2B 수정안 92~93행).

- 상담·클레임 요약: 상담 기록 → 손님 요청 요약, 추천·견적 결과, 사람이 확인할 점.
- 상담·클레임 분류: 전달 요약 + 정책 RAG 근거 → 유형·담당 팀·우선순위·처리 제안.
OpenAI(기본)가 실패하거나 키가 없으면 같은 출력 모양의 로컬 규칙으로 대신한다.
근거는 검색된 문단 키 안에서만 인용하게 검사한다(지어낸 출처 차단).
"""

import logging
import re

from app.admin import abuse, company_policy_rag, llm
from app.admin.departments import TEAM_CODES, TEAM_DESCRIPTIONS, TYPE_TO_TEAM

log = logging.getLogger(__name__)
TYPES = ("INQUIRY", "ISSUE", "CLAIM", "ERROR", "SALES")
PRIORITIES = ("LOW", "NORMAL", "HIGH", "URGENT")

# ---------- 상담·클레임 요약 ----------

HANDOFF_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "summary": {"type": "string", "description": "상담 전체 3문장 이내 요약"},
        "customer_request": {
            "type": "string",
            "description": "손님이 고객센터에 원하는 것 한 문장",
        },
        "check_points": {
            "type": "array",
            "items": {"type": "string"},
            "description": "사람이 확인할 점 0~4개",
        },
        "needs_human": {"type": "boolean"},
        "sentiment": {"type": "string", "enum": ["CALM", "CONCERNED", "ANGRY"]},
    },
    "required": ["summary", "customer_request", "check_points", "needs_human", "sentiment"],
}

HANDOFF_INSTRUCTIONS = """너는 PC 부품 쇼핑몰 고객센터의 '상담·클레임 요약'다.
상담 에이전트와 손님의 대화, 설문, 결제 견적을 읽고 고객센터 직원에게 넘길 전달 요약을 만든다.
- 사실만 쓴다. 대화에 없는 부품명·금액·날짜를 만들지 않는다.
- customer_request 는 손님이 '고객센터에' 원하는 처리(교환, 환불, 문의 답변, 견적 후속 등) 한 문장.
- check_points 는 직원이 직접 확인해야 할 것(구매일, 불량 증상 사진, 결제 번호 등)만.
- 욕설·위협이 있으면 sentiment=ANGRY, needs_human=true.
- 한국어 존댓말 없이 간결한 업무 문장으로 쓴다."""

_ANGRY = re.compile(r"환불\s*안\s*해|고소|신고|소비자원|최악|사기|당장|책임져|화가|어이없|열받")
_HUMAN = re.compile(r"상담원|사람|직원|전화|연결|매니저|담당자")


def _clean(text: str) -> str:
    """직원 화면에 보일 문장은 욕설을 가린다(원문은 메시지 기록에만 남김).

    화면 가림 전용이다. 횟수·제재 판단에는 쓰지 않는다(판정은 고객 도메인, 2026-12-14).
    """
    detection = abuse.detect(text)
    return detection.masked if detection.flagged else text


def _score(line: str) -> int:
    return sum(len(re.findall(p, line)) for _, p in _RULES) + len(_ANGRY.findall(line))


def _key_line(user_lines: list[str], fallback: str) -> str:
    """'네 다 해봤어요' 같은 짧은 대답 대신 요청이 담긴 손님 발화를 고른다."""
    score = _score
    best = max(user_lines, key=lambda line: (score(line), len(line) >= 12), default=None)
    return best if best is not None else fallback


def _local_handoff(consultation: dict, messages: list[dict], quote: dict | None) -> dict:
    user_lines = [
        m["content"].strip() for m in messages if m["role"] == "user" and m["content"].strip()
    ]
    key = _key_line(user_lines, consultation["purpose"])
    request = _clean(key[:140])
    joined = " ".join(user_lines)
    points = []
    if re.search(r"불량|고장|안\s*켜|소음|파손|깨져|작동", joined):
        points.append("불량 증상 사진·영상과 구매일 확인")
    if re.search(r"환불|반품|취소|교환", joined):
        points.append("주문·결제 번호와 수령일(청약철회 7일 이내 여부) 확인")
    if quote:
        points.append(
            f"결제 견적 {quote['payment_reference']} ({quote['total_amount']:,}원) 구성 확인"
        )
    if re.search(r"호환|안\s*맞|장착|인식", joined):
        points.append("부품 모델명과 메인보드·케이스 규격 확인")
    angry = bool(_ANGRY.search(joined))
    summary = f"{consultation['purpose']} 상담. 손님 발화 {len(user_lines)}건."
    if quote:
        summary += f" 결제 견적 {quote['total_amount']:,}원 있음."
    summary += f" 핵심 요청: {request}"
    return {
        "summary": summary,
        "customer_request": request,
        "check_points": points[:4],
        "needs_human": angry or bool(_HUMAN.search(joined)),
        "sentiment": "ANGRY" if angry else ("CONCERNED" if points else "CALM"),
    }


def handoff_agent(consultation: dict, messages: list[dict], quote: dict | None) -> tuple[dict, str]:
    """(전달 요약, 만든 주체)."""
    if llm.provider() == "openai":
        payload = {
            "consultation": {k: consultation[k] for k in ("purpose", "requirements", "status")},
            "messages": [{"role": m["role"], "text": m["content"][:600]} for m in messages[-24:]],
            "paid_quote": quote,
        }
        try:
            result, by = llm.structured(
                "handoff_summary", HANDOFF_INSTRUCTIONS, payload, HANDOFF_SCHEMA
            )
            result["check_points"] = [_clean(p) for p in result["check_points"] if p.strip()][:4]
            result["summary"] = _clean(result["summary"])
            result["customer_request"] = _clean(result["customer_request"])
            return result, by
        except llm.AgentModelError as error:
            log.warning("상담·클레임 요약 OpenAI 실패, 로컬 규칙 사용: %s", error)
    return _local_handoff(consultation, messages, quote), "local-rules"


# ---------- 상담·클레임 분류 ----------

TRIAGE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "type": {"type": "string", "enum": list(TYPES)},
        "department": {"type": "string", "enum": list(TEAM_CODES)},
        "priority": {"type": "string", "enum": list(PRIORITIES)},
        "title": {"type": "string", "description": "칸반 카드 제목 30자 이내"},
        "suggestion": {
            "type": "string",
            "description": "담당 팀이 할 일 2~4단계, 근거 문단 키를 [키] 로 인용",
        },
        "evidence_keys": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["type", "department", "priority", "title", "suggestion", "evidence_keys"],
}

TRIAGE_INSTRUCTIONS = f"""너는 PC 부품 쇼핑몰 고객센터의 '상담·클레임 분류'다.
전달 요약을 읽고 이슈 유형과 담당 팀을 정하고, 담당자가 할 일을 제안한다.
유형: INQUIRY(사양·호환·사용법 문의), ERROR(고장·오류 증상 진단), ISSUE(불량·교환·반품·배송 문제 처리),
CLAIM(불만·보상 요구·분쟁·악성 응대), SALES(구매 의향·견적 후속·대량 구매).
구분 기준:
- 증상(꺼짐·끊김·과열·인식 안 됨 등)만 말하고 교환·반품을 요구하지 않으면 ERROR. 교환·반품·환불을 요구하면 ISSUE.
- 결제 방법·할부·세금계산서·할인·추가 주문·견적 재발송처럼 돈을 내고 사는 과정의 질문은 SALES.
- 허위 광고·부당 청구·불친절·손해 배상처럼 회사 잘못을 따지는 말은 요구가 환불이어도 CLAIM.
팀: {", ".join(f"{k}={v}" for k, v in TEAM_DESCRIPTIONS.items())}.
기본 배정은 {TYPE_TO_TEAM} 이고, 근거가 분명할 때만 바꾼다.
우선순위: 손님이 화났거나 법정 기한(청약철회 7일 등)이 걸리면 HIGH, 위협·분쟁 예고는 URGENT.
제안에는 evidence 로 받은 문단만 [chunk_key] 로 인용하고, 받지 않은 법조문·정책을 지어내지 않는다.
근거가 부족하면 '근거 부족: 담당자 확인 필요'라고 쓴다."""

_RULES = (
    ("CLAIM", r"\*\*|보상|소비자원|고소|신고|사기|최악|분쟁|책임|배상|화가|열받|어이없|욕|무시"),
    ("ISSUE", r"교환|반품|환불|불량|파손|깨져|배송|누락|오배송|취소|청약\s*철회|안\s*왔"),
    ("ERROR", r"안\s*켜|꺼져|블루\s*스크린|재부팅|소음|과열|인식\s*안|오류|에러|고장|멈춰|깜빡"),
    (
        "SALES",
        r"구매|견적|할인|대량|법인|세금계산서|추가\s*주문|재구매|결제\s*하려|사려고|업그레이드\s*하고",
    ),
    ("INQUIRY", r"호환|규격|사양|지원\s*되|가능한가|맞나요|문의|궁금|어떻게|추천|차이"),
)


def _local_triage(handoff: dict, evidence: list[company_policy_rag.Evidence]) -> dict:
    text = " ".join(
        [handoff["summary"], handoff["customer_request"], *handoff.get("check_points", [])]
    )
    scores = {t: len(re.findall(p, text)) for t, p in _RULES}
    type_ = (
        max(TYPES, key=lambda t: (scores.get(t, 0), -TYPES.index(t)))
        if any(scores.values())
        else "INQUIRY"
    )
    if scores.get("CLAIM") and handoff.get("sentiment") == "ANGRY":
        type_ = "CLAIM"
    priority = "NORMAL"
    if handoff.get("sentiment") == "ANGRY" or re.search(r"청약\s*철회|7일|환불", text):
        priority = "HIGH"
    if re.search(r"고소|소비자원|신고", text):
        priority = "URGENT"
    keys = [e.chunk_key for e in evidence[:2]]
    steps = {
        "INQUIRY": "1) 모델명·규격 확인 2) 근거 문서 기준으로 답변 3) 필요하면 상담 에이전트에 재상담 연결",
        "ERROR": "1) 증상·발생 시점 확인 2) 원격 1차 점검 안내 3) 불량 판정 시 상담·클레임으로 이관",
        "ISSUE": "1) 주문·수령일 확인 2) 청약철회·보증 조건 대조 3) 교환·반품 접수와 회수 일정 안내",
        "CLAIM": "1) 담당자 직접 연락 2) 요구 사항·기한 정리 3) 보상 기준 검토 후 관리자 보고",
        "SALES": "1) 견적·예산 재확인 2) 할인·배송 정책 안내 3) 후속 연락 일정 등록",
    }[type_]
    cite = " ".join(f"[{k}]" for k in keys) if keys else "근거 부족: 담당자 확인 필요"
    return {
        "type": type_,
        "department": TYPE_TO_TEAM[type_],
        "priority": priority,
        "title": max(re.split(r"(?<=[.?!])\s+", handoff["customer_request"]), key=_score)[:30],
        "suggestion": f"{steps} 근거: {cite}",
        "evidence_keys": keys,
    }


def triage_agent(connection, handoff: dict) -> tuple[dict, list[dict], str]:
    """(분류 결과, 인용 근거 목록, 분류 주체)."""
    query = f"{handoff['customer_request']} {' '.join(handoff.get('check_points', []))}"
    evidence = company_policy_rag.retrieve(connection, query, limit=4)
    by = "local-rules"
    result = None
    if llm.provider() == "openai":
        payload = {
            "handoff": {
                k: handoff.get(k)
                for k in ("summary", "customer_request", "check_points", "sentiment", "needs_human")
            },
            "evidence": [
                {"chunk_key": e.chunk_key, "title": e.title, "text": e.text[:700]} for e in evidence
            ],
        }
        try:
            result, by = llm.structured(
                "ticket_triage", TRIAGE_INSTRUCTIONS, payload, TRIAGE_SCHEMA
            )
        except llm.AgentModelError as error:
            log.warning("상담·클레임 분류 OpenAI 실패, 로컬 규칙 사용: %s", error)
    if result is None:
        result = _local_triage(handoff, evidence)
    allowed = {e.chunk_key: e for e in evidence}
    result["evidence_keys"] = [k for k in result["evidence_keys"] if k in allowed]
    # 받지 않은 키를 [ ] 로 인용했으면 제안 문장에서 지운다.
    result["suggestion"] = re.sub(
        r"\[([^\]]+)\]", lambda m: m.group(0) if m.group(1) in allowed else "", result["suggestion"]
    ).strip()
    result["title"] = _clean(result["title"].strip()[:40] or handoff["customer_request"][:30])
    cited = [allowed[k].as_dict() for k in result["evidence_keys"]]
    return result, cited, by
