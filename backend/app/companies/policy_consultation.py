"""Answer customer-facing policy questions from the current seller's published passages."""

import os
import re
from pathlib import Path

from mysql.connector import Error as MySQLError

from app.companies.policy_documents import load_policy
from app.core.config import REPO_ROOT

_DEFAULT_ROOT = REPO_ROOT / "var" / "company-policies"
_SHIPPING_FEE = re.compile(
    r"(?:배송|택배|운송)(?:비(?:용)?|료)|(?:무료|유료)(?:배송|택배)"
    r"|(?:배송|택배)(?:은|는|이|가|에)?(?:얼마(?!나)|비용|무료|유료)"
)
_DELIVERY_TIME = re.compile(
    r"(?:배송(?!비|료)|택배(?!비|료)|출고|도착).{0,10}(?:기간|며칠|몇일|얼마나|언제|예정|일정|소요)"
    r"|(?:언제|며칠|몇일).{0,6}(?:배송|출고|도착|걸리)|(?:주문|결제)하면.{0,16}(?:받|도착)"
)
_INSTALLATION_FEE = re.compile(
    r"설치(?:비(?:용)?|료)|설치(?:는|도|에|할때|하는데)?(?:비용|얼마(?!나)|무료|유료)"
    r"|(?:유료|무료)(?:방문)?설치"
)
_INSTALLATION_SERVICE = re.compile(
    r"(?:방문설치|설치서비스|설치기사)|설치(?:도|를|까지)?해(?:주|줘)|설치(?:지원|지역)"
)
_ORDER_STATUS = re.compile(
    r"(?:운송장|송장번호|배송조회|배송추적|배송상태|주문번호)|(?:배송|택배).{0,10}어디쯤"
    r"|(?:(?:제|내|이번)주문|(?:주문|결제)(?:한|했|완료|된)).{0,30}(?:배송|택배|출고|받|도착|설치|언제와)"
)
_AFTER_SALE = re.compile(r"반품|반송|환불|교환|취소")
_GENERAL_POLICY = re.compile(r"(?:판매|회사|매장|판매처|쇼핑몰|스토어)(?:의)?정책")
_SHIPPING_POLICY = re.compile(r"(?:배송|택배)(?:과설치|및설치|·설치|설치)?(?:정책|안내)")
_INSTALLATION_POLICY = re.compile(r"설치(?:정책|안내)")
_LABELS = {
    "shipping_fee": "배송비",
    "delivery_time": "배송 소요 기간",
    "installation_fee": "설치비",
    "installation_service": "설치 서비스",
}


def policy_root() -> Path:
    path = Path(os.environ.get("BUILDWISE_POLICY_ROOT", _DEFAULT_ROOT))
    if not path.is_absolute():
        raise ValueError("BUILDWISE_POLICY_ROOT에는 절대 경로가 필요합니다.")
    return path


def format_policy_source(number: int, source: dict) -> str:
    citation = f"[{number}] {source['title']}"
    return f"{citation} — {source['url']}" if source["url"] else citation


def lookup_policy(question: str, *, domain: str, company_id: int) -> dict | None:
    text = "".join(question.split())
    if _AFTER_SALE.search(text):
        return None
    if _ORDER_STATUS.search(text):
        return {"status": {"order": "private"}, "passages": []}
    topics = []
    if _SHIPPING_FEE.search(text):
        topics.append("shipping_fee")
    if _DELIVERY_TIME.search(text):
        topics.append("delivery_time")
    if not topics and _SHIPPING_POLICY.search(text):
        topics.extend(("shipping_fee", "delivery_time"))
    installation_fee = _INSTALLATION_FEE.search(text)
    if installation_fee:
        topics.append("installation_fee")
    if _INSTALLATION_SERVICE.search(text) and (
        not installation_fee or re.search(r"가능|해주|지원|지역|제공", text)
    ):
        topics.append("installation_service")
    elif not installation_fee and _INSTALLATION_POLICY.search(text):
        topics.extend(("installation_fee", "installation_service"))
    if not topics and _GENERAL_POLICY.search(text):
        topics.extend(_LABELS)
    if not topics:
        return None

    status, passages = {}, []
    for topic in topics:
        try:
            document = load_policy(domain, company_id, topic, root=policy_root())
        except OSError, ValueError, MySQLError:
            status[topic] = "unavailable"
            continue
        if document is None:
            status[topic] = "unpublished"
            continue
        passages.append(
            {
                "topic": topic,
                "title": f"{document.title} (v{document.version})",
                "url": document.source_url,
                "text": document.text,
            }
        )
        status[topic] = "published"
    return {"status": status, "passages": passages}


def answer_policy(question: str, *, domain: str, company_id: int) -> dict | None:
    """Format a policy lookup for the document inspection CLI."""
    result = lookup_policy(question, domain=domain, company_id=company_id)
    if result is None:
        return None
    lines, sources = [], []
    passages = iter(result["passages"])
    for topic, status in result["status"].items():
        if status == "private":
            lines.append(
                "개별 주문의 배송·설치 진행 상황은 주문 내역이나 판매처에서 확인해 주세요."
            )
        elif status == "unavailable":
            lines.append(
                f"{_LABELS[topic]} 정책 문서를 현재 확인할 수 없어요. 판매처에 확인해 주세요."
            )
        elif status == "unpublished":
            lines.append(f"이 판매처가 등록한 {_LABELS[topic]} 정책이 없어 판매처 확인이 필요해요.")
        else:
            source = next(passages)
            sources.append({k: source[k] for k in ("title", "url")})
            lines.append(f"[{len(sources)}] {source['text']}")
    return {"text": "\n".join(lines), "sources": sources, "passages": result["passages"]}
