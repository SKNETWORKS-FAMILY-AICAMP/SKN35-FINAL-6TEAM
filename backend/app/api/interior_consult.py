"""Furniture catalog, customer consultations and simulated checkout."""

import json
import logging
import unicodedata
from contextlib import closing
from dataclasses import asdict, replace
from decimal import Decimal
from threading import Lock
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.routing import APIRoute
from mysql.connector import Error as MySQLError
from pydantic import ValidationError

from app.api.customers import session_from_cookie
from app.companies.policy_consultation import lookup_policy
from app.consultation import llm, safety
from app.contracts import interior_consult as c
from app.db.accounts import CustomerIdentity
from app.db.connection import get_pooled_connection
from app.domains.interior.admin_inventory import INTERIOR_COMPANY_ID
from app.domains.interior.consultation import generation, recommendation
from app.domains.interior.consultation import quote_catalog as catalog
from app.domains.interior.consultation.followup import QuoteFacts, QuoteHistory, memory_only
from app.domains.interior.consultation.layout import check_layout, parse_plan
from app.domains.interior.consultation.quote_dialogue import (
    QuoteRequest,
    build_quote_reply,
    cost_hypothesis,
    hypothetical_total,
    includes_fees,
    update_desk_preferences,
    update_owned,
)
from app.domains.interior.consultation.requirements import (
    Requirements,
    room_unit_confirmation,
    update_requirements,
)
from app.domains.interior.consultation.retrieval import open_retriever
from app.domains.interior.consultation.service import (
    _plan_matches,
    physical_evidence,
    purchase_topics,
)
from app.recorder import interior as records

_LOG = logging.getLogger(__name__)
_NO_STORE = {"Cache-Control": "no-store"}
_PRICE_NOTE = (
    "IKEA 영국 가격을 2026-11-30 유럽중앙은행 환율로 바꾼 참고 금액입니다. "
    "국내 판매가와 다르고 재고는 시연 수량입니다."
)
_ERRORS = {
    401: {"description": "가구 판매점 고객 로그인이 필요합니다."},
    503: {"description": "상품 DB나 상담 자료 색인을 쓸 수 없습니다."},
}
# Local Qdrant allows one client per directory, so turns that search the cards run one at a time.
_index_lock = Lock()


class _ConsultRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                response = await handler(request)
            except HTTPException as error:
                error.headers = {**(error.headers or {}), **_NO_STORE}
                raise
            response.headers.update(_NO_STORE)
            return response

        return handle


router = APIRouter(
    prefix="/api/interior-consult", tags=["가구 상담"], route_class=_ConsultRoute, responses=_ERRORS
)


def _customer(request: Request) -> CustomerIdentity:
    session = session_from_cookie(request, "interior", revalidate=True)
    if session is None:
        raise HTTPException(401, "로그인이 만료되었습니다. 다시 로그인해 주세요.")
    return session.identity


type Buyer = Annotated[CustomerIdentity, Depends(_customer)]


def _not_blocked(customer: Buyer) -> None:
    """관리자가 차단한 고객은 새 상담 말, 견적 확정, 결제를 못 한다."""
    safety.require_active("interior", customer.account_id)


def _check_request(
    marker: Annotated[str | None, Header(alias="X-Buildwise-Customer-Request")] = None,
) -> None:
    if marker != "1":
        raise HTTPException(403, "가구 상담 화면에서 다시 요청해 주세요.")


def _read_products(company_id: int, role: c.FurnitureRole) -> list[c.FurnitureProductOut]:
    category = catalog._CATEGORIES[role]
    categories = (category, "chair") if role == "chair" else (category,)
    with closing(get_pooled_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT i.category,i.sku,i.name,i.price,i.color,i.stock,i.specs,i.image_url "
            "FROM buildwise_interior.catalog_items i "
            "JOIN buildwise_interior.companies c ON c.company_id=i.company_id "
            "WHERE i.company_id=%s AND CAST(c.domain_id AS BINARY)='interior' "
            f"AND i.category IN ({', '.join(['%s'] * len(categories))}) "
            "AND i.stock>0 AND i.price>0 ORDER BY i.price,i.sku",
            (company_id, *categories),
        )
        rows = cursor.fetchall()
    urls = catalog._demo_urls() if company_id == INTERIOR_COMPANY_ID and rows else {}
    products = []
    for stored, sku, name, price, color, stock, raw, image in rows:
        specs = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
        if not isinstance(specs, dict):
            continue
        product_type = str(specs.get("product_type") or "").strip()
        # The quote engine applies the same rule, so the shelf and its quote list agree.
        if not catalog._is_requested_item(role, stored, product_type.casefold()):
            continue
        products.append(
            c.FurnitureProductOut(
                sku=sku,
                role=role,
                name=name,
                product_type=product_type or None,
                color=color or "",
                price=int(price),
                width_mm=catalog._measure(specs, "width_mm"),
                depth_mm=catalog._measure(specs, "depth_mm"),
                height_mm=catalog._measure(specs, "height_mm"),
                image_url=image if image and image.startswith("https://") else None,
                source_url=urls.get(sku)
                or (
                    specs.get("source_url")
                    if isinstance(specs.get("source_url"), str)
                    and specs["source_url"].startswith("https://")
                    else None
                ),
                stock=stock,
            )
        )
    return products


@router.get("/products", response_model=c.FurnitureProductsOut)
def list_products(
    customer: Buyer, role: Annotated[c.FurnitureRole, Query()]
) -> c.FurnitureProductsOut:
    company_id = customer.company_id
    try:
        items = _read_products(company_id, role)
    except (MySQLError, OSError, ValueError) as error:
        raise HTTPException(503, "판매점의 상품을 불러올 수 없습니다.") from error
    return c.FurnitureProductsOut(
        price_note=_PRICE_NOTE if company_id == INTERIOR_COMPANY_ID else None, items=items
    )


def _requirements(memory: c.FurnitureMemory) -> Requirements:
    values = memory.requirements.model_dump()
    area = values["area_pyeong"]
    return Requirements(**{**values, "area_pyeong": Decimal(area) if area else None})


def _memory(state: Requirements, basket: QuoteRequest) -> c.FurnitureMemory:
    area = state.area_pyeong
    try:
        return c.FurnitureMemory.model_validate(
            {
                "requirements": {
                    **asdict(state),
                    "area_pyeong": None if area is None else format(area, "f"),
                },
                "basket": asdict(basket),
            }
        )
    except ValidationError as error:
        raise HTTPException(422, "방 크기와 예산을 다시 확인해 주세요.") from error


def _screen_needs(note: str | None) -> tuple[c.FurnitureMemory, list[str] | None] | None:
    if not note:
        return None
    try:
        screen = json.loads(note)
        if not isinstance(screen, dict) or screen.get("step") not in (
            "room",
            "pick",
            "place",
            "quote",
        ):
            return None
        # The survey supplies customer preferences. Prices, stock and policy still come from the seller.
        needs = c.FurnitureMemory.model_validate(
            {
                "requirements": {"room_mm": screen["room_mm"]},
                "basket": {"budget": screen["budget_krw"], "categories": screen["wanted"]},
            }
        )
        owned = screen.get("owned_mm")
        roles = (
            list(owned)
            if isinstance(owned, dict) and owned.keys() <= catalog._CATEGORIES.keys()
            else None
        )
        return needs, roles
    except KeyError, ValueError, RecursionError:
        return None


def _checked_skus(skus, categories):
    if (
        not isinstance(skus, dict)
        or not skus.keys() <= set(categories)
        or any(not isinstance(sku, str) or not 0 < len(sku) <= 191 for sku in skus.values())
    ):
        raise HTTPException(422, "선택한 가구 정보를 다시 확인해 주세요.")
    return skus


def _cost_answer(company_id, state, basket, offered, selected, assumption, history, question):
    # 미리보기 소계는 0일 수 있다. 추천은 서버 기록으로만 식별하고 현재 판매점에서 다시 조회한다.
    skus = {r: item["sku"] for r, item in offered.items() if r in basket.categories}
    skus.update(_checked_skus(selected, basket.categories))
    items = {}
    if not skus or set(skus) != set(basket.categories):
        text = "계산할 상품이 정해지지 않았어요. 먼저 가구를 선택하거나 추천을 받아 주세요."
    else:
        try:
            items = catalog.find_quote_items(
                company_id, basket.categories, room_mm=state.room_mm, skus=skus
            )
        except (MySQLError, OSError, ValueError) as error:
            raise HTTPException(503, "판매점의 상품이나 추천 근거를 불러올 수 없습니다.") from error
        if items.keys() != skus.keys():
            text = "현재 판매점에서 구성 전체의 가격과 재고를 확인할 수 없어요. 상품을 다시 골라 주세요."
        else:
            previous_fee = None
            if "더" in question and len(history) >= 2 and history[-2]["role"] == "user":
                previous_fee = cost_hypothesis(history[-2]["content"])
            text = hypothetical_total(items, basket.budget, assumption, previous_fee)
            if any(
                offered.get(r, {}).get("sku") == item.sku
                and offered[r].get("price", item.price) != item.price
                for r, item in items.items()
            ):
                text = "추천 이후 가격이 바뀌어 현재 판매가를 반영했어요. " + text
    if isinstance(history, QuoteHistory):
        history.snapshot = {**history.snapshot, "reply_basis": "verified_fields"}
    return c.FurnitureAnswerOut(
        kind="consultation",
        text=text,
        memory=_memory(state, basket),
        sources=[
            c.FurnitureSourceOut(title=i.name, url=i.source_url, text=f"현재 상품가 {i.price:,}원")
            for i in items.values()
        ],
    )


def _answer(
    company_id: int,
    body: c.FurnitureMessageIn,
    question: str,
    history=(),
    stored=None,
    *,
    open_index=None,
) -> c.FurnitureAnswerOut:
    memory = stored or body.memory or c.FurnitureMemory()
    previous = _requirements(memory)
    basket = QuoteRequest(**memory.basket.model_dump())
    screen_roles = None
    if screen := _screen_needs(body.screen_note):
        survey, screen_roles = screen
        previous = replace(previous, room_mm=survey.requirements.room_mm)
        basket = replace(
            basket,
            budget=survey.basket.budget,
            categories=survey.basket.categories,
            active=basket.active or bool(survey.basket.categories),
        )
    snapshot = (
        history.snapshot if isinstance(history, QuoteHistory) else {"owned": [], "offered": {}}
    )
    if not isinstance(history, QuoteHistory):
        for message in history:
            if message["role"] == "user":
                snapshot["owned"] = update_owned(snapshot["owned"], message["content"])
                snapshot["desk_preferences"] = update_desk_preferences(
                    snapshot.get("desk_preferences", {}), message["content"]
                )
    owned = update_owned(snapshot["owned"], question, screen_roles=screen_roles)
    prior_preferences = snapshot.get("desk_preferences", {})
    preferences = update_desk_preferences(prior_preferences, question)
    wishes = recommendation.preferences(
        () if "furniture_preferences" in snapshot else history,
        question,
        {**snapshot.get("furniture_preferences", {}), **preferences},
    )
    snapshot = {**snapshot, "furniture_preferences": wishes}
    state = replace(previous, active=True) if basket.active else previous
    if confirmed_room := room_unit_confirmation(question, history):
        state = update_requirements(state, confirmed_room)
    state = update_requirements(state, question)
    hypothetical = cost_hypothesis(question)
    recall = memory_only(question)
    settings = json.loads(body.screen_note) if screen else {}
    if hypothetical and (isinstance(history, QuoteHistory) or settings.get("selected_skus")):
        return _cost_answer(
            company_id,
            state,
            basket,
            snapshot["offered"],
            settings.get("selected_skus", {}),
            hypothetical,
            history,
            question,
        )
    policy = (
        None if hypothetical else lookup_policy(question, domain="interior", company_id=company_id)
    )
    if screen:
        mode = settings.get("recommendation")
        if (
            mode == "interpret"
            and not hypothetical
            and not recall
            and not policy
            and settings["step"] in ("pick", "place")
            and state.room_mm
            and basket.budget
            and basket.categories
        ):
            try:
                mode = generation.recommendation_intent(question, history, basket.categories)
            except llm.ModelError as error:
                raise HTTPException(503, str(error)) from error
        if mode in ("preview", "quote", "price"):
            if not basket.categories or not state.room_mm or not basket.budget:
                missing = []
                if not state.room_mm:
                    missing.append("방 가로·세로(cm)")
                if not basket.categories:
                    missing.append("살 가구")
                if not basket.budget:
                    missing.append("가구에 쓸 전체 예산")
                if isinstance(history, QuoteHistory):
                    history.snapshot = {**snapshot, "owned": owned, "desk_preferences": preferences}
                return c.FurnitureAnswerOut(
                    kind="consultation",
                    text="다음 조건을 알려 주세요. " + " · ".join(missing),
                    sources=[],
                    memory=_memory(state, basket),
                )

            locked = _checked_skus(settings.get("selected_skus", {}), basket.categories)
            if settings.get("recommendation") == "interpret" and mode in ("quote", "price"):
                offered = _checked_skus(settings.get("offered_skus", {}), basket.categories)
                locked = offered | locked
            ceiling = settings.get("ceiling_mm")
            if ceiling is not None and (type(ceiling) is not int or ceiling <= 0):
                raise HTTPException(422, "방의 천장 높이를 확인해 주세요.")
            if mode == "price" and set(locked) != set(basket.categories):
                return c.FurnitureAnswerOut(
                    kind="consultation",
                    text="아직 모든 품목의 상품이 정해지지 않아 전체 금액을 확인할 수 없어요.",
                    memory=_memory(state, basket),
                    sources=[],
                )
            try:
                chosen = recommendation.recommend(
                    company_id,
                    tuple(dict.fromkeys(basket.categories)),
                    state.room_mm,
                    basket.budget,
                    locked,
                    wishes,
                    ceiling_mm=ceiling,
                )
            except (MySQLError, OSError, ValueError) as error:
                raise HTTPException(
                    503, "판매점의 상품이나 추천 근거를 불러올 수 없습니다."
                ) from error
            if isinstance(history, QuoteHistory) and mode != "price":
                history.snapshot = {
                    **snapshot,
                    "owned": owned,
                    "desk_preferences": preferences,
                    "offered": {
                        role: {"sku": item.sku, "name": item.name, "price": item.price}
                        for role, item in chosen.items()
                    },
                }
            if mode == "price":
                text = (
                    f"현재 화면에 있는 가구 {len(chosen)}개의 상품 합계는 {sum(i.price for i in chosen.values()):,}원입니다."
                    if chosen
                    else "현재 판매점의 가격·재고로 표시된 구성의 합계를 확인할 수 없어요."
                )
            else:
                text = (
                    f"예산 안에서 상품 자료와 치수를 확인한 가구 {len(chosen)}개입니다. 상품 합계는 {sum(i.price for i in chosen.values()):,}원입니다."
                    if chosen
                    else "현재 예산과 방 조건에서 상품 근거까지 확인된 구성을 찾지 못했습니다. 예산이나 필요한 가구를 조정해 주세요."
                )
            return c.FurnitureAnswerOut(
                kind="consultation" if mode == "price" else "quote",
                action="apply_recommended_build" if mode == "quote" and chosen else None,
                memory=_memory(state, basket),
                text=text,
                sources=[
                    c.FurnitureSourceOut(
                        title=i.name,
                        url=i.source_url,
                        text=f"{i.product_type or i.name} · {i.width_mm}×{i.depth_mm} mm · {i.price:,}원",
                    )
                    for i in chosen.values()
                ],
            )
    plan = parse_plan(body.plan.model_dump()) if body.plan else None
    facts = {}
    sources = []
    kind = "consultation"
    if plan and _plan_matches(state, plan):
        facts["layout"] = asdict(check_layout(plan, min_passage_mm=state.passage_mm))
        facts["plan"] = asdict(plan)
    elif plan:
        facts["layout"] = {"status": "stale"}

    if policy:
        kind = "policy"
        facts["policy"] = policy["status"]
        sources.extend(policy["passages"])
    topics = purchase_topics(question)
    quote = None
    if not hypothetical and (not policy or includes_fees(question)) and not recall:
        quote = build_quote_reply(
            question,
            basket,
            company_id=company_id,
            room_mm=state.room_mm or (plan.room_mm if plan else None),
            room_updated=state.room_mm != memory.requirements.room_mm,
            budget_from_screen=screen is not None,
            physical_check=bool(topics),
            offered=snapshot["offered"] if isinstance(history, QuoteHistory) else None,
            desk_preferences=preferences if generation.local_enabled() or preferences else None,
            preference_changed=preferences != prior_preferences,
        )
    if quote:
        kind, basket = "quote", quote.state
        facts["catalog"] = quote.facts
        sources += [
            {
                "title": item["name"],
                "url": item["source_url"],
                "text": f"{item['name']} {item['price']}원",
            }
            for item in quote.facts.get("items", {}).values()
            if item.get("source_url")
        ]
    memory = _memory(state, basket)
    conditions = memory.model_dump(mode="json", exclude_none=True)
    if stored is not None:
        prior = stored.model_dump(mode="json", exclude_none=True)
        facts["changed_conditions"] = {
            field: value
            for group, fields in conditions.items()
            for field, value in fields.items()
            if field != "active" and prior[group].get(field) != value
        }
    if body.screen_note:
        conditions["customer_screen"] = body.screen_note
    if owned:
        conditions["owned_furniture"] = owned
    if preferences:
        conditions["desk_preferences"] = preferences
    checked = None
    if generation.local_enabled() and not plan and not topics:
        checked = QuoteFacts.for_question(
            question,
            basket,
            facts.get("catalog", {}),
            owned,
            budget_changed=stored is not None and basket.budget != stored.basket.budget,
            policy=facts.get("policy"),
            room_mm=state.room_mm,
            preferences=preferences,
            preference_changed=preferences != prior_preferences,
        )
        if checked and checked.unavailable and not quote:
            if isinstance(history, QuoteHistory):
                history.snapshot = {
                    **snapshot,
                    "owned": owned,
                    "desk_preferences": preferences,
                    "reply_basis": "verified_fields",
                }
            return c.FurnitureAnswerOut(
                kind=kind, text=checked.unavailable, sources=[], memory=memory
            )
        if checked:
            facts["quote_check"] = {
                "requested": {
                    "balance": checked.balance,
                    "owned": checked.owned is not None,
                    "budget": checked.state_budget,
                    "total": checked.total,
                    "reason": checked.reason,
                },
                "budget_krw": basket.budget,
                "remaining_krw": checked.remaining,
                "balance_status": None
                if checked.remaining is None
                else (
                    "exceeds_budget"
                    if checked.remaining < 0
                    else "exact_budget"
                    if checked.remaining == 0
                    else "within_budget"
                ),
            }
            if checked.recall_room:
                facts["quote_check"]["requested"]["room"] = True
            if checked.wanted is not None:
                facts["quote_check"]["requested"]["wanted"] = list(checked.wanted)
    if not (policy or quote or plan or topics or checked) and (
        advice := generation.window_glare_advice(question)
    ):
        text, sources = advice
        if isinstance(history, QuoteHistory):
            history.snapshot = {
                **snapshot,
                "owned": owned,
                "desk_preferences": preferences,
                "reply_basis": "verified_fields",
            }
        return c.FurnitureAnswerOut(kind=kind, text=text, sources=sources, memory=memory)
    direct_quote = (
        checked
        and checked.total
        and checked.balance
        and checked.remaining is not None
        and len(checked.items) > 1
        and not checked.reason
        and not policy
    )
    cards = []
    try:
        if not direct_quote and kind != "policy" and not (recall and checked):
            query = llm.context_query(question, history)
            with _index_lock, (open_index or open_retriever)() as retriever:
                official = retriever.search_official(question)
                if official is not None:
                    cards = official[:6]
                elif topics:
                    cards = physical_evidence(retriever, question, topics)
                else:
                    ranked = retriever.search(question, limit=3)
                    additional = retriever.search(query, limit=3) if query != question else []
                    cards = list({card.key: card for card in [*ranked, *additional]}.values())[:6]
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        _LOG.warning("Furniture consultation cards are unavailable (%s)", type(error).__name__)
        if kind == "consultation":
            raise HTTPException(503, "상담 자료를 아직 연결하지 않았습니다.") from error
    basis = "verified_fields"
    if not direct_quote:
        try:
            text, used = generation.compose(
                question, history, conditions, cards, facts=facts, seller_sources=sources
            )
        except llm.ModelError as error:
            raise HTTPException(503, str(error)) from error
        if not checked or checked.accepts(text):
            basis = "model"
        elif not recall and not checked.unavailable:
            try:
                text, used = generation.compose(
                    question,
                    history,
                    conditions,
                    [],
                    facts={**facts, "verify_quote": True},
                    seller_sources=sources,
                )
                if checked.accepts(text):
                    basis = "model_retry"
            except llm.ModelError:
                _LOG.warning("Furniture quote retry failed, using verified fields")
    if basis == "verified_fields":
        text = " ".join(checked.sentences())
        used = [{"title": s["title"], "url": s.get("url")} for s in sources]
    if isinstance(history, QuoteHistory):
        offered = dict(snapshot["offered"])
        if quote:
            offered = {role: item for role, item in offered.items() if role in basket.categories}
            named = {
                role: {"sku": item["sku"], "name": item["name"], "price": item["price"]}
                for role, item in quote.facts.get("items", {}).items()
                if item["name"] in text
            }
            if named:
                if "desk" in named and (selected := quote.facts.get("desk_selection")):
                    old = offered.get("desk", {})
                    if (
                        quote.facts.get("referenced_items")
                        and old.get("sku") == named["desk"]["sku"]
                    ):
                        selected = old.get("selection", selected)
                    named["desk"]["selection"] = selected
                offered = named
        history.snapshot = {
            **snapshot,
            "owned": owned,
            "offered": offered,
            "desk_preferences": preferences,
            "reply_basis": basis,
        }
    if quote:
        for item in quote.facts.get("items", {}).values():
            if item["sku"] in quote.recommended_skus and not any(
                (
                    s.get("url") == item["source_url"]
                    if item["source_url"]
                    else s["title"] == item["name"]
                )
                for s in used
            ):
                used.append({"title": item["name"], "url": item["source_url"]})
    return c.FurnitureAnswerOut(kind=kind, text=text, sources=used, memory=memory)


def _db(call, *args):
    try:
        return call(*args)
    except (MySQLError, OSError) as error:
        raise HTTPException(
            503, "판매점의 상담·구매 기록에 연결할 수 없습니다. 다시 시도해 주세요."
        ) from error


@router.post(
    "/messages",
    response_model=c.FurnitureAnswerOut,
    dependencies=[Depends(_check_request), Depends(_not_blocked)],
    responses={403: {"description": "가구 상담 화면의 요청 헤더가 필요합니다."}},
)
def ask(customer: Buyer, body: c.FurnitureMessageIn) -> c.FurnitureAnswerOut:
    question = unicodedata.normalize("NFC", body.question).strip()
    if not question:
        raise HTTPException(422, "질문을 적어 주세요.")
    if body.session_id is None:
        body = body.model_copy(update={"session_id": uuid4(), "turn_id": uuid4()})

    def respond(history, stored):
        if safety.has_profanity(question):
            # 모델에 보내지 않고 안내만 남긴다. 상담 기억은 직전 값 그대로 둔다.
            return c.FurnitureAnswerOut(
                kind="screen",
                text=safety.PROFANITY_NOTICE,
                sources=[],
                memory=stored or body.memory or c.FurnitureMemory(),
            )
        return _answer(customer.company_id, body, question, history, stored)

    return _db(records.record, customer, body, respond)


@router.get("/sessions/{session_id}/messages", response_model=c.FurnitureTranscript)
def messages(customer: Buyer, session_id: UUID):
    return _db(records.transcript, customer, session_id)


@router.post(
    "/sessions/{session_id}/complete", status_code=204, dependencies=[Depends(_check_request)]
)
def complete(customer: Buyer, session_id: UUID) -> None:
    _db(records.complete, customer, session_id)


@router.post(
    "/quotes/confirm",
    response_model=UUID,
    dependencies=[Depends(_check_request), Depends(_not_blocked)],
)
def confirm(customer: Buyer, body: c.FurniturePurchaseIn):
    return _db(records.confirm, customer, body)


@router.post(
    "/purchases",
    response_model=c.FurniturePurchaseOut,
    dependencies=[Depends(_check_request), Depends(_not_blocked)],
)
def purchase(customer: Buyer, body: c.FurniturePurchaseIn):
    return _db(records.purchase, customer, body)


@router.get("/purchases", response_model=list[c.FurniturePurchaseOut])
def purchases(
    customer: Buyer,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
):
    return _db(records.history, customer, offset, limit)
