"""고객 상담 채팅의 안전 장치: 거친 표현 안내와 관리자가 차단한 고객 막기.

- has_profanity: 분명한 욕설만 가려낸다. 걸리면 상담 답은 모델 대신 짧은 안내를 준다.
- require_active: 관리자가 차단한 고객이면 새 상담 말, 견적 승인, 결제를 403 으로 막는다.

어드민 표는 읽기만 한다. 차단과 해제는 어드민 화면이 한다.

욕설 목록은 어드민 검토용 사전보다 일부러 짧다. 고객에게 보이는 안내가 "전원이 꺼져요",
"책상 두 개 새로 사고 싶어요" 같은 평범한 말에 뜨면 안 되기 때문이다. 일상어와 겹치는 말은
어드민 화면의 검토에 맡긴다.
"""

import logging
import re
import sqlite3
import unicodedata
from contextlib import closing
from datetime import UTC, datetime

from fastapi import HTTPException

log = logging.getLogger(__name__)

PROFANITY_NOTICE = (
    "거친 표현은 상담을 어렵게 해요. 필요한 조건을 다시 알려 주시면 이어서 도와드릴게요. "
    "같은 표현이 반복되면 관리자가 확인해 이용을 제한할 수 있어요."
)
BLOCKED_DETAIL = "이용이 제한된 계정입니다. 관리자 확인이 필요합니다."

# 공백으로 띄운 두 낱말이 이어 붙어 오탐이 나지 않게, 낱말 하나(공백·기호 사이) 안에서만 찾는다.
_WORD = re.compile(r"[0-9A-Za-z가-힣ㄱ-ㅎㅏ-ㅣ]+")
_DIGITS = re.compile(r"\d+")

# 평소 말과 겹치는 어근은 뺐다: 꺼져, 닥쳐, 졸라, 존나, 새끼, 대가리, 주둥이, 등신, 개새, 개색.
# '시' 로 적는 시발·시빨·시팔 은 "동시발송", "작동시발생" 처럼 일반 낱말 가운데에도 끼므로 _SI_FORMS 로 따로 본다.
_ROOTS = (
    "씨발",
    "씨빨",
    "쓰발",
    "씨팔",
    "ㅅㅂ",
    "ㅆㅂ",
    "ㅅㅃ",
    "병신",
    "븅신",
    "빙신",
    "ㅂㅅ",
    "ㅄ",
    "개새끼",
    "개색끼",
    "개세끼",
    "개쉐끼",
    "개섀끼",
    "좆",
    "좇같",
    "좃같",
    "ㅈ같",
    "지랄",
    "염병",
    "썅",
    "쌍놈",
    "쌍년",
    "엠창",
    "느금",
    "니애미",
    "미친놈",
    "미친년",
    "개소리",
)
# '시' 로 적는 형태는 낱말 맨 앞이나 맨 끝에 올 때, 또는 욕에 붙는 말이 바로 이어질 때만 욕으로 본다.
# 숫자를 끼운 "시1발" 도 같다. "5시발송" 처럼 앞에 숫자가 붙은 낱말은 맨 앞으로 치지 않는다.
_SI_FORMS = re.compile(r"^시\d*[발빨팔]|시\d*[발빨팔]$|시\d*[발빨팔](?:놈|년|새끼|새키|롬|련|럼)")
# 어근을 품은 일반 낱말. 찾기 전에 지운다.
_HARMLESS = (
    "시발점",
    "시발역",
    "시발지",
    "시발택시",
    "시발자동차",
    "병신년",
    "전염병",
    "감염병",
)
_ENGLISH = re.compile(r"\b(?:fuck\w*|shit\w*|bitch\w*|bastard|asshole)\b", re.IGNORECASE)


def has_profanity(text: str) -> bool:
    """분명한 욕설이 들어 있으면 True. 애매한 말은 False 로 둔다."""
    flat = unicodedata.normalize("NFC", text).lower()
    if _ENGLISH.search(flat):
        return True
    for word in _WORD.findall(flat):
        for harmless in _HARMLESS:
            word = word.replace(harmless, "")
        if _SI_FORMS.search(word):
            return True
        # "씨1발" 처럼 숫자를 끼운 변형도 잡는다.
        plain = _DIGITS.sub("", word)
        if any(root in word or root in plain for root in _ROOTS):
            return True
    return False


# 상점별 어드민 표가 있는 스키마. 팀 DB 의 한 연결로 두 스키마를 모두 읽는다.
_SCHEMAS = {"pc": "dev_database", "interior": "buildwise_interior"}
_warned: set[str] = set()


def _utc_now() -> str:
    """어드민이 admin_user_blocks 에 적는 시각과 같은 형식 (app/admin/store.py now()).

    기간을 정한 차단은 그 때가 지나면 풀려야 한다. 전에는 unblocked_at 만 보아서
    기간이 지나도 계속 막혔다 (이슈 #244). 어드민 화면은 이미 이 조건으로 센다.
    """
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _blocked_in_mysql(storefront: str, account_id: int) -> bool:
    from app.db.connection import get_pooled_connection

    schema = _SCHEMAS[storefront]
    with closing(get_pooled_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            f"SELECT 1 FROM {schema}.admin_user_blocks WHERE user_id=%s AND unblocked_at IS NULL"
            " AND (blocked_until IS NULL OR blocked_until > %s) LIMIT 1",
            (account_id, _utc_now()),
        )
        return cursor.fetchone() is not None


def _blocked_in_sqlite(storefront: str, account_id: int, store) -> bool:
    previous = store.current_mode(), store.current_storefront()
    store.set_mode("team")
    store.set_storefront(storefront)
    try:
        path = store.database_path()
    finally:
        store.set_mode(previous[0])
        store.set_storefront(previous[1])
    # 어드민이 아직 만들지 않은 파일을 읽기만 하려고 새로 만들지 않는다.
    if not path.exists():
        return False
    uri = f"{path.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as connection:
        found = connection.execute(
            "SELECT 1 FROM admin_user_blocks WHERE user_id=? AND unblocked_at IS NULL"
            " AND (blocked_until IS NULL OR blocked_until > ?) LIMIT 1",
            (account_id, _utc_now()),
        ).fetchone()
    return found is not None


def _read_block(storefront: str, account_id: int) -> bool:
    from app.admin import store

    if store.admin_db_backend() == "mysql":
        return _blocked_in_mysql(storefront, account_id)
    return _blocked_in_sqlite(storefront, account_id, store)


def is_blocked(storefront: str, account_id: int | None) -> bool:
    """관리자가 차단한 고객이면 True. 로그인하지 않은 손님과 확인 실패는 False 다."""
    if account_id is None or storefront not in _SCHEMAS:
        return False
    try:
        return _read_block(storefront, account_id)
    except Exception as error:
        # 차단 목록을 못 읽었다고 상담을 멈추지 않는다. 같은 원인은 한 번만 남긴다.
        key = f"{storefront}:{type(error).__name__}"
        if key not in _warned:
            _warned.add(key)
            log.warning("차단 목록을 읽지 못해 통과시켰습니다 (%s, %s)", storefront, key)
        return False


def require_active(storefront: str, account_id: int | None) -> None:
    if is_blocked(storefront, account_id):
        raise HTTPException(403, BLOCKED_DETAIL)
