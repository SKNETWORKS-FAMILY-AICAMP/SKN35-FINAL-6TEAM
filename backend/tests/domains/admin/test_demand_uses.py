"""판매 통계의 용도·공간과 예산 집계. PC와 가구는 서로 다른 말로 센다."""

import pytest

from app.admin.demand import budget_band, budget_of, wanted_uses


def test_pc_survey_comes_before_words():
    survey = {"survey": {"purposes": ["gaming", "video"], "budget": 1_500_000}}
    assert wanted_uses("pc", survey, ["사무용으로 써요"]) == {"게임", "영상 편집"}
    assert budget_of(survey, ["예산은 300만원"]) == 1_500_000
    assert wanted_uses("pc", {}, ["게이밍 PC 신규 조립"]) == {"게임"}


def test_interior_counts_rooms_and_never_pc_uses():
    said = ["침실이랑 아이방에 둘 가구요. 게임도 해요", "예산은 50만 원이에요"]
    assert wanted_uses("interior", {}, said) == {"침실", "아이 방"}
    assert budget_band("interior", budget_of({}, said)) == "50~100만 원"


def test_team_titles_are_not_counted():
    assert wanted_uses("pc", {}, ["PC 상담"]) == set()
    assert wanted_uses("interior", {}, ["가구 상담"]) == set()


@pytest.mark.parametrize(
    ("said", "budget"),
    [
        ("100만원 이하로 부탁해요", 1_000_000),
        ("예산 1,200,000원", 1_200_000),
        ("예산은 1.5백만 원 정도", 1_500_000),
        ("예산은 100만원이요\n예산을 80만원으로 줄일게요", 800_000),
        ("배송비 3,000원이 맞나요", None),
        ("예산은 아직 모르겠어요", None),
    ],
)
def test_budget_needs_a_budget_word(said, budget):
    assert budget_of({}, said.split("\n")) == budget


@pytest.mark.parametrize("storefront", ["pc", "interior"])
def test_band_edges(storefront):
    assert budget_band(storefront, 1_000_000) == "100~200만 원"
    assert budget_band(storefront, 9_000_000).endswith("이상")
