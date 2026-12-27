"""받아쓴 글 정규화: 모델 맥락의 수만 바꾸고, 일반 말과 값은 그대로 둡니다."""

import pytest

from app.domains.hardware.pc_consultation import voice_lexicon
from app.voice.linking import CatalogIndex
from app.voice.normalize import _edit_distance, jamo, normalize, parse_sino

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


# 띄어 받아쓴 수와 소수. 반만 바꾸면 값이 달라집니다("팔백 50W", "백 50만 원").
@pytest.mark.parametrize(
    ("heard", "expected"),
    [
        ("파워는 팔백 오십 와트요", "파워는 850W요"),
        ("램 삼십 이 기가", "램 32GB"),
        ("사 점 오 기가헤르츠", "4.5GHz"),
        ("오 점 이 오 기가헤르츠", "5.25GHz"),
        ("예산은 백 오십만 원", "예산은 150만 원"),
        ("삼백 20만 원", "320만 원"),
        ("이십만 오천 원", "20만 5000 원"),
        ("알티엑스 오천 칠십 십육 기가", "RTX 5070 16GB"),
    ],
)
def test_split_numbers_keep_their_value(heard, expected):
    assert norm(heard) == expected


@pytest.mark.parametrize(
    ("heard", "expected"),
    [("이십 삼십만 원", "이십 30만 원"), ("사십 오십 인치", "사십 50인치")],
)
def test_two_numbers_side_by_side_are_not_joined(heard, expected):
    assert norm(heard) == expected


# 자모 하나가 다르게 적힌 도메인 낱말. 첫 줄은 실제 마이크에서 나온 오류입니다(2026-12-01).
@pytest.mark.parametrize(
    ("heard", "expected"),
    [
        ("플로드 코드 돌릴 보성능 컴퓨터 추천해 줘", "클로드 코드 돌릴 고성능 컴퓨터 추천해 줘"),
        ("컴퓨터 보성능으로요", "컴퓨터 고성능으로요"),
        ("라이전 칠 구팔공공 엑스쓰리디요", "Ryzen 7 9800X3D요"),
        ("아이젠 오 칠천육백은 발열 괜찮아요", "Ryzen 5 7600은 발열 괜찮아요"),
        ("고어 울트라 세븐 이육오 케이", "Core Ultra 7 265K"),
        ("고어울트라 세븐 이육오 케이", "Core Ultra 7 265K"),
        ("엠닷투 엔브이엔이 일 테라", "M.2 NVMe 1TB"),
        ("그래피타드로 할게요", "그래픽카드로 할게요"),
    ],
)
def test_sound_alike_domain_words_are_fixed(heard, expected):
    assert norm(heard) == expected


@pytest.mark.parametrize(
    "plain",
    [
        "구성비가 궁금해요",
        "네이밍은 나중에 볼게요",
        "설치 대상도 알려 주세요",
        "프리미엄 케이스로요",
        "메모로 남겨 주세요",
        "베이스는 흰색이 좋아요",
        "보급형으로 해 주세요",
        "저성능이어도 괜찮아요",
        "개인용 컴퓨터 하나요",
        "그래픽카드로 해 주세요",
        "업그레이드하고 싶어요",
        "고성능 게이밍 컴퓨터로 사무용까지요",
    ],
)
def test_real_words_are_not_pulled_to_domain_words(plain):
    assert norm(plain) == plain


def test_near_word_lists_stay_distinct():
    words = [word.replace(" ", "") for word in voice_lexicon.NEAR_WORDS]
    assert len(set(words)) == len(words)
    assert all(len(word) >= 3 for word in words)
    # 낱말끼리 허용 차이 안에 있으면 어느 쪽으로 고칠지 정할 수 없습니다.
    for i, first in enumerate(words):
        for other in words[i + 1 :]:
            limit = 2 if min(len(first), len(other)) >= 5 else 1
            assert _edit_distance(jamo(first), jamo(other), limit) > limit, (first, other)
    assert not voice_lexicon.NEAR_KEEP & set(words)


def test_normalizing_twice_changes_nothing_more():
    for text in (
        "알티엑스 오공칠공 티아이랑 라이젠 칠 구팔공공 엑스쓰리디 디디알 파이브",
        "플로드 코드 돌릴 보성능 컴퓨타",
    ):
        once = norm(text)
        assert norm(once) == once


def test_sino_numbers_parse_place_values():
    assert parse_sino("오천칠십", 0) == (5070, 4)
    assert parse_sino("백오십만", 0) == (1_500_000, 4)
    assert parse_sino("이백육십오", 0) == (265, 5)
    assert parse_sino("이삼일", 0) == (2, 1)
