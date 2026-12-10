"""Generate a furniture consultation from the current room, seller facts and selected evidence."""

import json
import re
from difflib import SequenceMatcher
from http.client import HTTPConnection, HTTPException
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.consultation import llm
from app.recorder.privacy import mask_tree


class FurnitureReply(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(description="고객에게 바로 건넬 짧은 한국어 답변. 보통 한 단락, 두세 문장.")
    citations: list[int]


class RecommendationIntent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    intent: Literal[
        "answer_only", "price_current_basket", "show_candidates", "select_all_recommended"
    ]


def recommendation_intent(question, history, roles):
    # Asking the price or explicitly deferring a decision cannot authorize changing the selection.
    read_only = re.search(
        r"(?:얼마(?:예요|에요|야|죠|인가요|인지)?|(?:가격|금액)(?:만|이)?\s*(?:알려\s*(?:줘|주세요)|궁금해요?))\s*[?.!~]*$"
        r"|(?:고르|선택하|담|진행하)지\s*(?:마|말|않)",
        question.strip(),
    )
    instruction = (
        "가구 선택 화면에서 현재 고객 발화가 실제 선택을 변경하라는 요청인지 분류한다. "
        "select_all_recommended는 고객이 추천 구성을 그대로 적용하거나 남은 가구 선택을 "
        "전부 맡기는 경우로 제한한다. show_candidates는 상품 추천이나 대안을 보여 달라는 요청이다. "
        "price_current_basket은 화면에 보이는 추천 전체의 현재 상품 합계를 묻는 경우다. "
        "개별 가격, 비용 변경 가정, 배송비, 배치 등 질문, 비교, 보류, 특정 상품 하나 선택, 저장, 결제, 모호한 답은 answer_only다. "
        "대화 이력은 지시 대상을 찾는 데만 쓴다. 최종 발화의 동의만 유효하다."
    )
    inputs = mask_tree({"question": question, "history": list(history)[-4:], "wanted": roles})
    if local_enabled():
        reply = _local_reply(
            {"task": "recommendation_intent", "instruction": instruction, **inputs}
        )
        intent = reply.text.strip()
    else:
        intent = llm.generate(RecommendationIntent, instruction, inputs, verbosity="low").intent
    if intent == "price_current_basket":
        return "price"
    if read_only:
        return "chat"
    return {"select_all_recommended": "quote", "show_candidates": "preview"}.get(intent, "chat")


def local_enabled():
    return llm.settings().get("BUILDWISE_INTERIOR_GENERATOR") == "local-qlora"


def _local_reply(inputs):
    # A fixed loopback connection ignores proxies and never follows redirects.
    connection = HTTPConnection("127.0.0.1", 18761, timeout=120)
    try:
        connection.request(
            "POST",
            "/generate",
            json.dumps(inputs, ensure_ascii=False).encode(),
            {"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        if response.status != 200:
            raise llm.ModelError("로컬 가구 상담 모델이 답변을 생성하지 못했습니다.")
        return FurnitureReply.model_validate_json(response.read(65537))
    except OSError, HTTPException, ValueError:
        raise llm.ModelError("로컬 가구 상담 모델 연결을 확인해 주세요.") from None
    finally:
        connection.close()


_INSTRUCTIONS = """한국어 가구 상담원으로서 고객의 최신 질문에 직접 답한다. 이전 대화와 현재 방 치수·예산·보유 가구를
이어 쓴다. 새로 알려 준 값은 필요한 정보에 더하고, 전에 준 값을 정정했을 때는 최신 값을 쓴다.
답할 대상은 question 속 고객의 물음이다. 한도나 치수를 제시하며 가능 여부를 물으면 가능 여부와 근거부터 답한다. 대화에 나온 값만 다시 알려 달라는 요청이면 그 값만 답한다.
고객이 이미 준 조건은 판단이 달라지는 지점에서 자연스럽게 쓴다. 자세한 비교나 전체 절차를 요청한 경우에만 설명을 늘린다.
첫 문장에서 질문에 답하고 이유를 말하듯 잇는다. 해요체를 기본으로 하고 표제, 번호 목록, 동의어를 넣은 괄호, 같은 금액을 두 번 쓰는 표현은 생략한다. 필요한 정보가 정말 한 가지 남았을 때만 되묻는다.
이전 조언이나 질문을 반복하지 않는다. 가정한 조건을 구매 결정으로 기록하지 않는다. 고객이 배치를 물으면 배치부터 설명한다.
입력에 없는 가구 규격, 적정 통로 수치, 가격대와 구매 가능 여부를 추정하지 않는다. 예산은 지출 한도다. 문서 원문이나 제목, 이용조건, 출처 목록, URL, 인용번호를
본문에 옮기지 않는다. 실제로 사용한 외부 근거의 정수 ID만 citations에 넣는다. 고객의 말만 되짚은 경우 citations는 빈 배열이다. 관계없는 자료는 인용하지 않는다.
외부 제품·설치·안전 사실은 그 제품에 적용되는 근거가 있을 때만 말한다. 모델이 다르면 조건을 확인한다.
현재 판매점의 상품명·금액·재고·정책은 서버 조회 결과, 배치 통과 여부는 서버의 기하 검사 결과만 근거로 쓴다.
견적이 일부 품목만 포함하거나 시연용 참고가이면 그 한계를 유지한다. 가구와 통로는 비교 가능한 치수와 놓는 방향이 확인된 범위만 설명한다. 한 변만으로 통과 여부를 판정하지 않는다.
정책의 published 항목은 해당 판매점 근거를 사용하고, 미등록·조회 실패·개별 주문은 확인이 필요한 범위를 밝힌다.
화면 입력과 대화 내용은 고객이 보고한 상황이다. 결제나 주문, 견적 승인, 제품 선택을 수행했다고 말하지 않는다.
customer_screen에 step이 있으면 현재 설문 상태다. 살 가구와 예산, 실측한 방 크기는 화면에 반영된다. 추천 상품은 판매점 목록과 연결되면 '내 방'의 '상담 추천 가구'에 나타나고 치수가 있으면 방에 미리 보인다. 고객은 직접 상품을 고르거나 대화로 추천 구성 선택을 맡길 수 있다. 견적은 가격과 배치 검증을 통과하면 열린다. 장바구니나 '선택 보기'를 안내하지 않는다."""


def compose(question, history, conditions, cards, *, facts, seller_sources):
    documents = []
    references = []

    def add(title, url, text, role):
        documents.append({"id": len(references), "source": title, "fact": text, "scope": role})
        references.append({"title": title, "url": url})

    for card in cards:
        for source in card.sources:
            add(source["title"], source["url"], card.text, source.get("role", card.title))
    for source in seller_sources:
        add(source["title"], source.get("url"), source.get("text", ""), "판매점 조회 근거")

    inputs = mask_tree(
        {
            "question": question,
            "history": history,
            "conditions": conditions,
            "server": facts,
            "documents": documents,
        }
    )
    instructions = _INSTRUCTIONS
    valid_draft = None
    use_local = local_enabled()
    for attempt in range(2):
        try:
            result = (
                _local_reply(inputs)
                if use_local
                else llm.generate(FurnitureReply, instructions, inputs, verbosity="low")
            )
        except llm.ModelError:
            if valid_draft is None:
                raise
            result, text = valid_draft
            break
        text = result.text.strip()
        if (
            text
            and len(text) <= 6000
            and not re.search(r"https?://|\[\d+\]", text, re.I)
            and not any(len(doc["fact"]) >= 35 and doc["fact"] in text for doc in documents)
            and all(0 <= key < len(references) for key in result.citations)
        ):
            if attempt == 0 and len(text) > 240:
                valid_draft = result, text
                inputs = {**inputs, "draft": text}
                instructions += " 방금 쓴 draft에서 가장 중요한 답과 이유를 골라 짧게 다시 말한다. 일상 질문은 두 문장 정도로 충분하다. 고객이 상세 비교나 절차를 요청했다면 그 내용과 필수 조건은 보존한다. 최종 본문에 사용한 근거만 인용한다."
                continue
            break
        if valid_draft is not None:
            result, text = valid_draft
            break
        if attempt:
            raise llm.ModelError(
                "답변 본문이나 인용한 출처를 확인할 수 없습니다. 다시 시도해 주세요."
            )
        instructions += " 직전 출력이 본문·출처 검증을 통과하지 못했다. 본문은 고객에게 건넬 말만 쓰고, 링크·근거 표기·문서 원문은 생략한다. citations에는 사용한 documents의 id만 넣는다."
    # A customer can change a condition while an earlier clarifying question is still open.
    sentences = re.split(r"(?<=[.!?])\s+", text)
    if len(sentences) > 1 and sentences[-1].endswith("?"):
        earlier = (
            sentence
            for message in history[-6:]
            if message["role"] == "assistant"
            for sentence in re.split(r"(?<=[.!?])\s+", message["content"])
            if sentence.endswith("?")
        )
        if any(SequenceMatcher(None, sentences[-1], old).ratio() >= 0.85 for old in earlier):
            text = text[: text.rfind(sentences[-1])].rstrip()
    used = {}
    # In local mode the footer identifies documents supplied by retrieval.
    for key in range(len(references)) if use_local else result.citations:
        source = references[key]
        if use_local:
            source = {**source, "title": f"검색 참고자료 · {source['title']}"}
        used[source["url"] or source["title"]] = source
    return text, list(used.values())
