"""받아쓴 글 정규화: 모델 맥락의 수만 바꾸고, 일반 말과 값은 그대로 둡니다."""

import pytest

from app.domains.hardware.pc_consultation import voice_lexicon
from app.voice.linking import CatalogIndex
from app.voice.normalize import normalize, parse_sino

INDEX = CatalogIndex(
    [
        voice_lexicon.gpu_family(n)
        for n in ("GeForce RTX 5070", "GeForce RTX 4090", "RTX 5000 Ada Generation")
    ]
)
LEX = voice_lexicon.lexicon(INDEX)


def norm(text: str) -> str:
    return normalize(text, LEX).text


@pytest.mark.parametrize(
    ("heard", "expected"),
    [
        ("알티엑스 오공칠공 티아이로 해 주세요", "RTX 5070 Ti로 해 주세요"),
        ("rtx 5070ti 얼마예요", "RTX 5070 Ti 얼마예요"),
        ("RTX 50 70 TI", "RTX 5070 Ti"),
        ("알티엑스 오공 칠공 티아이", "RTX 5070 Ti"),
        ("라이젠 칠 구팔공공 엑스쓰리디", "Ryzen 7 9800X3D"),
        ("라이젠 5 7600 엑스 3D", "Ryzen 5 7600X3D"),
        ("아이세븐 일사칠공공 케이에프", "i7-14700KF"),
        ("아이 9 14900K", "i9-14900K"),
        ("코어 울트라 세븐 이백육십오 케이", "Core Ultra 7 265K"),
        ("인텔 아크 비오팔공", "인텔 Arc B580"),
        ("알엑스 칠구공공 엑스티엑스", "RX 7900 XTX"),
        ("디디알 파이브 삼십이 기가", "DDR5 32GB"),
        ("엠닷투 엔브이엠이 일 테라", "M.2 NVMe 1TB"),
        ("엔브이엠이 투 테라 두 개", "NVMe 2TB 두 개"),
        ("파워는 팔백오십 와트 골드로요", "파워는 850W 골드로요"),
        ("백사십사 헤르츠", "144Hz"),
        ("예산은 백오십만 원", "예산은 150만 원"),
        ("오천칠십 그래픽카드", "5070 그래픽카드"),
        ("사천구십 쓰면", "4090 쓰면"),
        ("알티엑스오공칠공티아이랑라이젠칠구팔공공엑스쓰리디", "RTX 5070 Ti랑Ryzen 7 9800X3D"),
        ("오공칠공이랑 오공팔공", "5070이랑 5080"),
    ],
)
def test_spoken_model_names_become_catalog_spelling(heard, expected):
    assert norm(heard) == expected


@pytest.mark.parametrize(
    "plain",
    [
        "이삼일 안에 받을 수 있어요",
        "삼사 년은 쓸 거예요",
        "오천 원 차이면 그냥 좋은 걸로",
        "삼천 원 더 내면 배송 빨라요",
        "램은 이 개 꽂을게요",
        "일이 주 정도 기다릴 수 있어요",
        "삼성 제품이 좋아요",
        "그래픽카드 티아이 붙은 걸로 바꿔 줘",
        "지금 사도 돼요",
    ],
)
def test_words_outside_model_context_stay(plain):
    assert norm(plain) == plain


def test_garbled_number_is_left_for_the_confirmation_step():
    assert norm("알티엑스 오곡칠공 티아이로") == "RTX 오곡칠공 티아이로"


# 받아쓰기 모델이 실제로 낸 모양(2026-12-01 합성음 왕복). 숫자와 한글이 섞이거나 띄어 써집니다.
@pytest.mark.parametrize(
    ("heard", "expected"),
    [
        ("3백만 원 안쪽에서", "300만 원 안쪽에서"),
        ("2백50만 원", "250만 원"),
        ("오천 칠십 그래픽 카드", "5070 그래픽 카드"),
        ("4천 90 쓰면", "4090 쓰면"),
        ("4천 구십 쓰면", "4090 쓰면"),
        ("4공 9공은 빼고 4공 8공 슈퍼까지만", "4090은 빼고 4080 SUPER까지만"),
        ("오공 70 아니 오공 80으로", "5070 아니 5080으로"),
        ("오공 7공, 아니 5080으로", "5070, 아니 5080으로"),
    ],
)
def test_mixed_and_split_numbers_from_real_transcripts(heard, expected):
    assert norm(heard) == expected


@pytest.mark.parametrize(
    "plain",
    [
        "5천 원 차이면",
        "3천 원 더 내면",
        "오천 원 차이",
        "케이스는 4천디 에어플로우로요",
        "50 70대 손님",
    ],
)
def test_round_thousands_and_money_are_not_model_numbers(plain):
    assert norm(plain) == plain


def test_normalizing_twice_changes_nothing_more():
    once = norm("알티엑스 오공칠공 티아이랑 라이젠 칠 구팔공공 엑스쓰리디 디디알 파이브")
    assert norm(once) == once


def test_sino_numbers_parse_place_values():
    assert parse_sino("오천칠십", 0) == (5070, 4)
    assert parse_sino("백오십만", 0) == (1_500_000, 4)
    assert parse_sino("이백육십오", 0) == (265, 5)
    assert parse_sino("이삼일", 0) == (2, 1)
