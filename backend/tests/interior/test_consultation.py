"""Exercise the furniture-only RAG path, including the CLI and layout gates."""

import json
from collections.abc import Iterator

import pytest

from app.domains.interior.consultation import __main__ as cli
from app.domains.interior.consultation.layout import parse_plan
from app.domains.interior.consultation.retrieval import DEFAULT_CARDS, index_cards, open_retriever
from app.domains.interior.consultation.service import consult
from app.rag.embeddings import DIMENSION


class FixtureEmbedder:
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


def test_cli_outputs_sources_and_checks_measured_plan(index, tmp_path, plan_data, capsys):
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
    assert "keyword" in output and "900mm" in output
    assert "www.codil.or.kr" in output
