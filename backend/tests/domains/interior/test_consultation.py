"""Exercise the furniture-only RAG path, including the CLI and layout gates."""

import json
from collections.abc import Iterator

import pytest

from app.api import interior_consult as api
from app.domains.interior.consultation import __main__ as cli
from app.domains.interior.consultation.bge import DIMENSION, model_schema
from app.domains.interior.consultation.layout import parse_plan
from app.domains.interior.consultation.retrieval import (
    DEFAULT_CARDS,
    DEFAULT_SUPPLEMENT,
    index_cards,
    open_retriever,
)
from app.domains.interior.consultation.service import consult


class FixtureEmbedder:
    checkpoint_sha256 = model_schema()["checkpoint_sha256"]

    def token_report(self, chunks):
        return {"truncated_count": 0}

    def embed_documents(self, texts) -> Iterator[list[float]]:
        for text in texts:
            assert text.strip()
            yield [1.0] + [0.0] * (DIMENSION - 1)


@pytest.fixture
def index(tmp_path):
    # Keep these conversation probes tied to the original eight cards as the corpus grows.
    seed_ids = {f"interior-{number:02d}" for number in range(1, 9)}
    rows = DEFAULT_CARDS.read_text(encoding="utf-8").splitlines()
    seed = tmp_path / "seed-cards.jsonl"
    seed.write_text(
        "\n".join(row for row in rows if row.strip() and json.loads(row)["id"] in seed_ids),
        encoding="utf-8",
    )
    path = tmp_path / "qdrant-interior"
    assert index_cards(seed, path, FixtureEmbedder()) == len(seed_ids)
    return path


@pytest.fixture
def plan_data():
    return {
        "room_mm": [3200, 4000],
        "bed": [0, 600, 1100, 2000],
        "desk": [2650, 600, 550, 1200],
        "chair_space": [2000, 600, 650, 1200],
        "keep_clear": [[1100, 0, 900, 300]],
        "passage": [1100, 0, 900, 3300],
    }


def test_pull_out_compartment_retrieves_opening_path(index, tmp_path):
    with open_retriever(index, tmp_path / "empty-model-cache") as retriever:
        cards = retriever.search("화장대의 맨 아래 칸을 당기면 걸려요.")
        assert cards[0].key == "interior-06"
        assert retriever.search("의자를 한 칸 당길 때 필요한 통로 폭은요?")[0].key != "interior-06"


def test_multiple_turns_use_cited_cards_and_known_measurements(index, tmp_path):
    with open_retriever(index, tmp_path / "empty-model-cache") as retriever:
        assert retriever.mode == "keyword"
        first = consult("4평 방에 침대랑 책상을 넣고 공간도 나누고 싶어요", retriever=retriever)
        assert first.status == "clarification"
        assert first.state.area_pyeong == 4
        assert first.layout_check is None
        assert {card.key for card in first.sources} == {
            "interior-01",
            "interior-02",
            "interior-03",
            "interior-05",
        }
        assert "방 안쪽 가로×세로" in first.text
        assert "공부하는 구역만" in first.text

        second = consult(
            "천장에 구멍 못 뚫어요. 책상에서 침대가 안 보였으면 해요. "
            "방 320×400cm, 침대 110×200cm, 책상 120×55cm, 의자 사용 공간 65cm, "
            "파티션 받침 20cm, 통로는 최소 80cm.",
            retriever=retriever,
            state=first.state,
        )
        assert second.state.room_mm == (3200, 4000)
        assert second.state.intent == "privacy"
        assert second.state.ceiling_drilling is False
        assert second.layout_check is None
        assert {card.key for card in second.sources} == {
            "interior-02",
            "interior-04",
            "interior-06",
        }
        assert "700mm가 남아요" in second.text and "희망 통로 폭 800mm보다 좁아요" in second.text
        assert all(
            source["url"].startswith("https://")
            for card in second.sources
            for source in card.sources
        )
        assert retriever.search("LH 공동주택 BIM", topics=("LH BIM",)) == []
        other = consult("그래픽카드 추천해주세요", retriever=retriever, state=second.state)
        assert other.status == "out_of_scope" and other.sources == ()


def test_layout_uses_supplied_opening_and_passage_and_rejects_stale_plan(
    index, tmp_path, plan_data
):
    plan = parse_plan(plan_data)
    with open_retriever(index, tmp_path / "empty-model-cache") as retriever:
        first = consult(
            "침대 책상 배치요. 방 320×400cm, 침대 110×200cm, 책상 120×55cm, 통로는 최소 90cm.",
            retriever=retriever,
            plan=plan,
        )
        assert first.status == "checked"
        assert first.layout_check is not None and first.layout_check.status == "passed"
        assert first.layout_check.passage_mm == 900
        assert "개폐 영역이 통로와 겹쳐요" in first.text
        separate = parse_plan({**plan_data, "keep_clear": [[0, 0, 300, 300]]})
        assert (
            "개폐 영역이 통로와 겹쳐요"
            not in consult("도면대로 배치해도 될까요?", retriever=retriever, plan=separate).text
        )

        privacy = consult(
            "책상에서 침대를 가리고 싶어요", retriever=retriever, state=first.state, plan=plan
        )
        assert privacy.status == "clarification"
        assert "침대와 책상 기본 배치" in privacy.text and "침대 가림막의 위치" in privacy.text

        blocked = consult(
            "책상에서 침대를 가리고 싶어요",
            retriever=retriever,
            state=first.state,
            plan=parse_plan({**plan_data, "divider": [1200, 1000, 200, 1500]}),
        )
        assert blocked.layout_check is not None and blocked.layout_check.status == "blocked"
        assert "파티션 영역이 통로를 침범" in blocked.text

        unlabeled = consult("330×400cm", retriever=retriever, state=first.state, plan=plan)
        assert unlabeled.layout_check is None and unlabeled.status == "clarification"

        stale = consult(
            "300×400cm로 다시 쟀어요", retriever=retriever, state=first.state, plan=plan
        )
        assert stale.state.room_mm == (3000, 4000)
        assert stale.status == "clarification" and stale.layout_check is None

    missing_openings = {key: value for key, value in plan_data.items() if key != "keep_clear"}
    with pytest.raises(ValueError, match="keep_clear"):
        parse_plan(missing_openings)


@pytest.fixture
def cli_model(monkeypatch):
    requests = []
    monkeypatch.setattr(cli.llm, "enabled", lambda: True)

    def generate(schema, instruction, inputs, *, verbosity):
        assert verbosity == "low"
        requests.append(inputs)
        return schema(
            text=f"가상 모델 답변 {len(requests)}",
            citations=[doc["id"] for doc in inputs["documents"]],
        )

    monkeypatch.setattr(cli.llm, "generate", generate)
    return requests


def test_cli_requires_model_before_answering(capsys, monkeypatch):
    monkeypatch.setattr(cli.llm, "enabled", lambda: False)
    assert cli.main(["consult", "-q", "소파를 분리해서 옮길 수 있을까요?"]) == 1
    output = capsys.readouterr()
    assert "상담 모델" in output.err and "상담>" not in output.out


def test_cli_outputs_sources_and_checks_measured_plan(
    index, tmp_path, plan_data, capsys, cli_model
):
    file = tmp_path / "layout.json"
    file.write_text(json.dumps(plan_data), encoding="utf-8")
    result = cli.main(
        [
            "consult",
            "--index-path",
            str(index),
            "--model-cache",
            str(tmp_path / "empty-model-cache"),
            "--layout",
            str(file),
            "-q",
            "침대랑 책상을 배치하고 싶어요. 통로는 최소 90cm.",
        ]
    )
    assert result == 0
    output = capsys.readouterr().out
    assert "상담> 가상 모델 답변 1" in output
    assert cli_model[0]["server"]["layout"]["status"] == "passed"
    assert cli_model[0]["conditions"]["requirements"]["passage_mm"] == 900
    assert "www.codil.or.kr" in output


def test_cli_policy_question_preserves_furniture_context(
    index, tmp_path, capsys, monkeypatch, cli_model
):
    def policy(question, *, domain, company_id):
        assert (domain, company_id) == ("interior", 27)
        if question != "배송비는요?":
            return None
        return {
            "status": {"shipping_fee": "published"},
            "passages": [
                {
                    "title": "시험 정책",
                    "url": "https://example.org/shipping",
                    "text": "시험용 배송 조건",
                }
            ],
        }

    monkeypatch.setattr(api, "lookup_policy", policy)
    result = cli.main(
        [
            "consult",
            "--company-id",
            "27",
            "--index-path",
            str(index),
            "--model-cache",
            str(tmp_path / "empty-model-cache"),
            "-q",
            "침대 옆에 놓을 파티션 책상을 찾고 있어요.",
            "-q",
            "배송비는요?",
            "-q",
            "오른쪽만 가리면 돼요.",
        ]
    )
    assert result == 0
    output = capsys.readouterr().out
    before, after = output.split("[1] 시험 정책 — https://example.org/shipping")
    assert "가상 모델 답변 2" in before and "가상 모델 답변 3" in after
    assert cli_model[1]["server"]["policy"] == {"shipping_fee": "published"}
    assert cli_model[2]["history"][0]["content"] == cli_model[0]["question"]
    assert cli_model[2]["history"][-1]["content"] == "가상 모델 답변 2"


def test_chosen_divider_and_visual_zoning_across_turns(index, tmp_path):
    with open_retriever(index, tmp_path / "empty-cache") as retriever:
        first = consult("침대 옆에 놓을 파티션 책상을 찾고 있어요.", retriever=retriever)
        right = consult("오른쪽만 가리면 돼요.", state=first.state, retriever=retriever)
        assert [card.key for card in right.sources] == ["interior-07"]
        assert "위치·높이·폭" in right.text

        no_holes = consult("천장에 구멍을 못 뚫는데 침대를 가리고 싶어요.", retriever=retriever)
        floor = consult("바닥에 세워도 돼요.", state=no_holes.state, retriever=retriever)
        assert [card.key for card in floor.sources] == ["interior-04"]
        assert "받침" in floor.text

        zone = consult("공부하는 곳만 구분할래요.", retriever=retriever)
        for reply in (zone, consult("침대는 보여도 돼요.", state=zone.state, retriever=retriever)):
            assert [card.key for card in reply.sources] == ["interior-05"]
        unrelated = consult("시야를 가릴 필요는 없어요.", retriever=retriever)
        assert unrelated.status == "out_of_scope"


def test_unknown_adhesive_rail_requires_product_evidence(index, tmp_path):
    with open_retriever(index, tmp_path / "empty-cache") as retriever:
        first = consult("침대 가리는 커튼을 접착식 레일로 달 수 있을까요?", retriever=retriever)
        more = consult(
            "벽지는 그대로고 커튼 무게는 2kg이에요.", state=first.state, retriever=retriever
        )
        named = consult("어반콘셉트 제품이에요.", state=more.state, retriever=retriever)
        for reply in (first, more, named):
            assert reply.status == "insufficient" and reply.sources == ()
            assert all(term in reply.text for term in ("제조사", "모델", "부착면", "무게"))
        changed = consult(
            "접착식 레일 말고 바닥형 파티션은요?", state=first.state, retriever=retriever
        )
        assert [card.key for card in changed.sources] == ["interior-04"]
        general = consult("침대랑 책상 배치를 도와주세요.", state=more.state, retriever=retriever)
        assert general.state.divider_topic is None and general.sources
        assert consult("열차 레일은 어떻게 만들어요?", retriever=retriever).status == "out_of_scope"


def test_adhesive_rail_limits_stay_with_the_named_manufacturer(index, tmp_path):
    index_cards(DEFAULT_SUPPLEMENT, index, FixtureEmbedder())
    with open_retriever(index, tmp_path / "empty-cache") as retriever:
        first = consult(
            "Urban Concepts의 접착식 커튼 레일 설치면을 알려주세요.", retriever=retriever
        )
        surface = consult("벽지에도 쓸 수 있나요?", state=first.state, retriever=retriever)
        weight = consult("커튼 무게는 2kg인데 괜찮나요?", state=surface.state, retriever=retriever)
        for reply in (first, surface, weight):
            assert [card.key for card in reply.sources] == ["interior-09"]
            assert "2.5kg" in reply.text and "3.5kg" in reply.text
        desk = consult(
            "어반콘셉트 책상은 침대 옆에 배치할까요?", state=surface.state, retriever=retriever
        )
        assert "2.5kg" not in desk.text and desk.state.rail_manufacturer is None
        for question in (
            "어반콘셉트 제품이 아니라 다른 접착식 커튼 레일이에요.",
            "다른 회사 커튼 레일인데 허용 하중은요?",
            "벽지는 똑같은데 레일 모델을 바꿨어요.",
            "벽지인데 다른 회사 제품에 Urban Concepts 조건을 써도 되나요?",
            "벽지인데 가상 타사 것도 되나요?",
            "벽지에도 다른 제조사 제품을 쓸 수 있나요?",
        ):
            unknown = consult(question, state=surface.state, retriever=retriever)
            assert unknown.status == "insufficient" and not unknown.sources
            assert "2.5kg" not in unknown.text and "3.5kg" not in unknown.text


def test_product_scope_comes_from_each_card_and_ambiguous_aliases_are_not_attributed(
    index, tmp_path
):
    def fixture_card(key, brand, alias):
        return {
            "id": key,
            "category": "침실 상담",
            "title": f"{brand} 레일 시험용 자료",
            "text": f"{brand}의 가상 모델 자료입니다.",
            "topics": ["접착식 커튼 레일"],
            "manufacturer_names": [brand, alias, "공통 별칭"],
            "sources": [
                {"title": "시험용 문서", "url": "https://example.org/fixture", "role": "가상"}
            ],
        }

    cards = tmp_path / "rail-fixtures.jsonl"
    cards.write_text(
        "\n".join(
            json.dumps(card, ensure_ascii=False)
            for card in (
                fixture_card("fixture-a", "시험사 A", "가상 하나"),
                fixture_card("fixture-b", "시험사 B", "가상 둘"),
                {
                    **fixture_card("fixture-desk", "시험사 A", "가상 하나"),
                    "topics": ["파티션 책상"],
                },
            )
        ),
        encoding="utf-8",
    )
    index_cards(cards, index, FixtureEmbedder())
    with open_retriever(index, tmp_path / "empty-cache") as retriever:
        first = consult("가상하나의 접착식 커튼 레일은 어떤 설치면에 써요?", retriever=retriever)
        second = consult("시험사 A 말고 가상둘 제품이에요.", state=first.state, retriever=retriever)
        ambiguous = consult(
            "공통별칭 접착식 커튼 레일은요?", state=second.state, retriever=retriever
        )
        assert [card.key for card in first.sources] == ["fixture-a"]
        assert [card.key for card in second.sources] == ["fixture-b"]
        assert ambiguous.status == "insufficient" and ambiguous.sources == ()
