"""상담에서 고객이 원한 분야(#180)와 용도·공간·예산을 센다.

실제 상담은 분야 목록을 따로 저장하지 않는다. 그래서 고객이 한 말의 낱말과
설문에 적은 보유 부품에서 분야를 찾는다. 상담 한 건은 분야마다 한 번만 센다.
"""

import re

# 낱말이 다른 말에 묻히지 않게 한다. 예: 프로그램의 램, 키보드의 보드, 데스크탑의 데스크.
_WORDS = {
    "pc": {
        "cpu": r"(?<![a-z])cpu(?![a-z])|시피유|프로세서|라이젠",
        "motherboard": r"메인 ?보드|마더 ?보드",
        "ram": r"(?<![a-z])ram(?![a-z])|(?<![가-힣])램|메모리",
        "gpu": r"(?<![a-z])(?:gpu|rtx)(?![a-z])|그래픽 ?카드|글카|지포스|라데온",
        "storage": r"(?<![a-z])(?:ssd|hdd|nvme)(?![a-z])|저장 ?장치|저장 ?공간|하드 ?디스크",
        "psu": r"파워 ?서플라이|(?<![가-힣])파워(?!풀|포인트|유저)",
        "case": r"케이스",
        "cooler": r"쿨러|쿨링|수랭|공랭",
    },
    "interior": {
        "bed": r"침대",
        "desk": r"책상|데스크(?!탑)",
        "chair": r"의자|체어",
        "wardrobe": r"옷장|장롱",
        "sofa": r"소파|쇼파",
        "table": r"테이블|식탁",
    },
}


def wanted_categories(storefront: str, requirements: dict, messages: list[str]) -> set[str]:
    words = _WORDS["interior" if storefront == "interior" else "pc"]
    found = set(requirements.get("categories") or [])
    survey = requirements.get("survey") or {}
    found.update(key for key in survey.get("owned") or {} if key in words)
    text = "\n".join(messages).lower()
    found.update(category for category, pattern in words.items() if re.search(pattern, text))
    return found


_PURPOSES = {"gaming": "게임", "image": "이미지 편집", "video": "영상 편집", "other": "일반 작업"}
# PC는 쓰는 용도, 가구는 놓을 공간으로 센다. 가구 상담은 설문을 저장하지 않아 고객이 한 말에서 찾는다.
_USES = {
    "pc": {
        "게임": r"게임|게이밍|배틀 ?그라운드|(?<![가-힣])배그|오버워치|스팀 ?게임",
        "이미지 편집": r"포토샵|(?:사진|이미지) ?(?:편집|보정|작업)|일러스트",
        "영상 편집": r"영상 ?(?:편집|작업)|프리미어|유튜브 ?(?:편집|제작)|렌더링",
        "일반 작업": r"사무|문서 ?작업|인강|인터넷 ?강의|작업용",
    },
    "interior": {
        "침실": r"침실|안방",
        "거실": r"거실",
        "서재·공부방": r"서재|공부 ?방|작업 ?방",
        "주방·식당": r"주방|부엌|다이닝",
        "아이 방": r"(?:아이|아기|자녀|아들|딸) ?방",
        "옷방": r"옷 ?방|드레스 ?룸",
        "원룸": r"원룸|자취 ?방|오피스텔",
        "사무실": r"사무실",
    },
}
_BANDS = {
    "pc": (
        (1_000_000, "100만 원 미만"),
        (2_000_000, "100~200만 원"),
        (3_000_000, "200~300만 원"),
        (None, "300만 원 이상"),
    ),
    "interior": (
        (300_000, "30만 원 미만"),
        (500_000, "30~50만 원"),
        (1_000_000, "50~100만 원"),
        (2_000_000, "100~200만 원"),
        (None, "200만 원 이상"),
    ),
}
_WON = r"(\d[\d,]*(?:\.\d+)?)\s*(백만|만|천)?\s*원"
# 배송비나 상품 값을 예산으로 세지 않게, 예산이라는 말이나 한도를 뜻하는 말이 붙은 금액만 본다.
_BUDGET = re.compile(
    rf"예산[^\d\n]{{0,12}}{_WON}|{_WON}\s*(?:이하|이내|안쪽|안에서|안으로|까지|선에서)"
)
_UNIT = {None: 1, "천": 1_000, "만": 10_000, "백만": 1_000_000}


def _number(value) -> int | None:
    return value if type(value) is int and value > 0 else None


def wanted_uses(storefront: str, requirements: dict, texts: list[str]) -> set[str]:
    """PC는 설문에서 고른 용도를 먼저 쓰고, 설문이 없을 때만 말에서 찾는다."""
    survey = requirements.get("survey") or {}
    if storefront != "interior":
        chosen = {_PURPOSES[p] for p in survey.get("purposes") or [] if p in _PURPOSES}
        if chosen:
            return chosen
    text = "\n".join(texts)
    words = _USES["interior" if storefront == "interior" else "pc"]
    return {name for name, pattern in words.items() if re.search(pattern, text)}


def budget_of(requirements: dict, messages: list[str]) -> int | None:
    """저장된 예산을 먼저 쓰고, 없으면 고객이 마지막으로 말한 예산을 쓴다.

    PC 상담은 설문(survey.budget), 가구 상담은 장바구니(basket.budget)에 예산을 담는다.
    """
    survey = requirements.get("survey") or {}
    basket = requirements.get("basket") or {}
    saved = (
        _number(survey.get("budget"))
        or _number(basket.get("budget"))
        or _number(requirements.get("budget"))
    )
    if saved:
        return saved
    found = None
    for match in _BUDGET.finditer("\n".join(messages)):
        amount, unit = (match[1], match[2]) if match[1] else (match[3], match[4])
        found = int(float(amount.replace(",", "")) * _UNIT[unit])
    return found or None


def budget_bands(storefront: str) -> list[str]:
    return [label for _, label in _BANDS["interior" if storefront == "interior" else "pc"]]


def budget_band(storefront: str, budget: int) -> str:
    for limit, label in _BANDS["interior" if storefront == "interior" else "pc"]:
        if limit is None or budget < limit:
            return label
    raise AssertionError("마지막 구간에는 한도가 없다")
