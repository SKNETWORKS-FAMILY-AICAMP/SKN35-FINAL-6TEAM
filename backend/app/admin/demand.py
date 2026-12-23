"""상담에서 고객이 원한 분야를 센다(#180).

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
