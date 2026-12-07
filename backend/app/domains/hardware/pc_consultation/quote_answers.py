"""Identify quote totals and prepare server-calculated facts for the consultation model."""

import re

from .catalog import LABELS

_PROGRESS = re.compile(
    r"(?:전체|부품|구성|견적|금액|가격|선택|구매)(?:의|한|한부품)?(?:합계|총액|소계)"
    r"|(?:지금까지|여태)(?:선택한|고른|담은)?(?:부품)?(?:은|는|이|가|들|전부|다)*"
    r"(?:총얼마|얼마|총액|소계|합계)"
    r"|(?:선택한부품|고른부품|이구성|이견적|현재견적|전체견적|총금액|견적금액|남은예산|잔여예산|예산잔액)"
    r"(?:은|는|이|가|을|를|으로|까지)?(?:얼마|합계|총액|알려|보여|확인|계산|정리|남|[?!.]*$)"
    r"|(?:예산|금액).{0,5}(?:얼마나?남|얼마나?초과|초과했|남았|넘었)"
    r"|(?:이구성|이견적|선택한부품).{0,8}예산(?:안|내|을넘)"
    r"|^(?:현재|지금)?(?:총얼마|합계|소계|총액|남은예산|견적얼마|얼마남)(?:예요|에요|인가요|야|아요|았어요|죠|나요|줘)?[?!.]*$"
)


def asks_for_progress(question: str) -> bool:
    return bool(_PROGRESS.search("".join(question.split())))


def progress(budget: int, items: list[dict], missing: list[str]) -> dict:
    subtotal = sum(item["unit_price"] * item["quantity"] for item in items)
    return {
        "items": [
            {
                key: item[key]
                for key in (
                    "part_name_snapshot",
                    "quantity",
                    "unit_price",
                    "price_status",
                    "price_basis",
                )
            }
            for item in items
        ],
        "subtotal_krw": subtotal,
        "remaining_krw": budget - subtotal,
        "missing": [LABELS[role] for role in missing],
    }
