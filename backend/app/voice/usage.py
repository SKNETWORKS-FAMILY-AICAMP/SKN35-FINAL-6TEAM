"""읽기 합성 글자 수 원장. 공급자를 부르기 전에 예약합니다.

기본은 메모리 원장(MemoryLedger)이라 서버를 다시 켜면 하루·누적 셈이 처음부터입니다.
BUILDWISE_TTS_USAGE_DB 로 파일 경로를 주면 SQLite 원장(UsageLedger)을 써서 다시 켜도 남깁니다.
"""

import sqlite3
from collections import OrderedDict, deque
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from time import monotonic

# 한국은 서머타임이 없어 고정 시차로 충분합니다(Windows 에는 tz 데이터가 없을 수 있습니다).
KST = timezone(timedelta(hours=9), "KST")


class BudgetExceeded(Exception):
    def __init__(self, message: str, retry_after: int):
        super().__init__(message)
        self.retry_after = retry_after


class MemoryLedger:
    """UsageLedger 와 같은 규칙을 프로세스 메모리에서 셉니다. 로컬 DB 파일을 만들지 않습니다."""

    def __init__(
        self,
        *,
        daily_chars: int,
        total_chars: int,
        now: Callable[[], datetime] = lambda: datetime.now(KST),
    ):
        self.daily_chars = daily_chars
        self.total_chars = total_chars
        self._now = now
        self._days: dict[str, int] = {}
        self._lock = Lock()

    def reserve(self, chars: int) -> None:
        now = self._now().astimezone(KST)
        day = now.date().isoformat()
        with self._lock:
            today = self._days.get(day, 0)
            if sum(self._days.values()) + chars > self.total_chars:
                raise BudgetExceeded(
                    "음성 합성 누적 한도에 도달했습니다. 브라우저 음성으로 읽습니다.", 24 * 3600
                )
            if today + chars > self.daily_chars:
                tomorrow = datetime.combine(
                    now.date() + timedelta(days=1), datetime.min.time(), KST
                )
                raise BudgetExceeded(
                    "오늘 음성 합성 한도에 도달했습니다. 브라우저 음성으로 읽습니다.",
                    max(1, int((tomorrow - now).total_seconds())),
                )
            self._days[day] = today + chars

    def used(self) -> tuple[int, int]:
        """(오늘, 누적) 글자 수."""
        day = self._now().astimezone(KST).date().isoformat()
        with self._lock:
            return self._days.get(day, 0), sum(self._days.values())


class UsageLedger:
    """하루 상한과 누적 상한을 함께 봅니다. 실패한 합성도 환급하지 않습니다."""

    def __init__(
        self,
        path: Path,
        *,
        daily_chars: int,
        total_chars: int,
        now: Callable[[], datetime] = lambda: datetime.now(KST),
    ):
        self.path = path
        self.daily_chars = daily_chars
        self.total_chars = total_chars
        self._now = now
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing_connection(path) as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS speech_usage (day TEXT PRIMARY KEY, chars INTEGER NOT NULL)"
            )

    def reserve(self, chars: int) -> None:
        now = self._now().astimezone(KST)
        day = now.date().isoformat()
        with closing_connection(self.path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT chars FROM speech_usage WHERE day = ?", (day,)
                ).fetchone()
                today = row[0] if row else 0
                total = connection.execute(
                    "SELECT COALESCE(SUM(chars), 0) FROM speech_usage"
                ).fetchone()[0]
                if total + chars > self.total_chars:
                    raise BudgetExceeded(
                        "음성 합성 누적 한도에 도달했습니다. 브라우저 음성으로 읽습니다.", 24 * 3600
                    )
                if today + chars > self.daily_chars:
                    tomorrow = datetime.combine(
                        now.date() + timedelta(days=1), datetime.min.time(), KST
                    )
                    raise BudgetExceeded(
                        "오늘 음성 합성 한도에 도달했습니다. 브라우저 음성으로 읽습니다.",
                        max(1, int((tomorrow - now).total_seconds())),
                    )
                connection.execute(
                    "INSERT INTO speech_usage (day, chars) VALUES (?, ?) "
                    "ON CONFLICT(day) DO UPDATE SET chars = chars + excluded.chars",
                    (day, chars),
                )
            except BaseException:
                connection.execute("ROLLBACK")
                raise
            connection.execute("COMMIT")

    def used(self) -> tuple[int, int]:
        """(오늘, 누적) 글자 수."""
        day = self._now().astimezone(KST).date().isoformat()
        with closing_connection(self.path) as connection:
            row = connection.execute(
                "SELECT chars FROM speech_usage WHERE day = ?", (day,)
            ).fetchone()
            total = connection.execute(
                "SELECT COALESCE(SUM(chars), 0) FROM speech_usage"
            ).fetchone()[0]
        return (row[0] if row else 0), total


class SessionMeter:
    """상담 세션마다 합성 글자와 요청 빈도를 셉니다. 세션이 실제로 받은 답 글자에 예산을 묶습니다.

    서버가 만든 확인 질문은 답처럼 예산에 더합니다(grant). 첫 말부터 질문이 나와도 서버 음성으로 읽게.
    질문은 답 없이도 만들 수 있으므로 세션마다 max_granted 글자(질문 서너 개)까지만 더합니다.
    즉시 반응(고정 문장)은 여기서 세지 않습니다. 서버 캐시에 한 번 만들어 두고 다시 씁니다.
    max_chars 를 주면 답을 아무리 많이 받아도 그만큼까지만 읽습니다. 하루 한도를 한 사람이 다 쓰지 못하게.
    base_chars 는 답과 상관없이 세션마다 주는 글자입니다. 화면이 스스로 하는 말(조건을 채웠다는 안내,
    말로 한 결제를 다시 묻는 말 등)은 상담 답이 아니라서 답 글자에 묶으면 상담 초반에 예산이 바닥나고,
    그 뒤 문장이 브라우저 음성으로 바뀌어 한 대화에 목소리 둘이 섞입니다. 하루 한도(UsageLedger)는 그대로입니다.
    """

    def __init__(
        self,
        *,
        ratio: int = 3,
        per_minute: int = 40,
        max_sessions: int = 512,
        max_granted: int = 200,
        base_chars: int = 0,
        max_chars: int | None = None,
        clock: Callable[[], float] = monotonic,
    ):
        self.ratio = ratio
        self.per_minute = per_minute
        self.max_sessions = max_sessions
        self.max_granted = max_granted
        self.base_chars = base_chars
        self.max_chars = max_chars
        self._clock = clock
        self._used: OrderedDict[str, int] = OrderedDict()
        self._granted: dict[str, int] = {}
        self._answered: dict[str, int] = {}
        self._hits: dict[str, deque[float]] = {}
        self._lock = Lock()

    def hit(self, session: str) -> None:
        """요청 빈도. 캐시 적중도 셉니다."""
        now = self._clock()
        with self._lock:
            hits = self._hits.setdefault(session, deque())
            while hits and now - hits[0] >= 60:
                hits.popleft()
            if len(hits) >= self.per_minute:
                raise BudgetExceeded(
                    "음성 요청이 너무 잦습니다. 잠시 뒤 다시 시도해 주세요.",
                    max(1, int(60 - (now - hits[0])) + 1),
                )
            hits.append(now)
            self._remember(session)

    def grant(self, session: str, chars: int) -> None:
        """서버가 만든 질문의 글자를 읽기 예산에 더합니다. 세션마다 max_granted 글자까지만."""
        with self._lock:
            granted = self._granted.get(session, 0)
            self._granted[session] = min(self.max_granted, granted + chars)
            self._remember(session)

    def charge(self, session: str, answer_chars: int | Callable[[], int], chars: int) -> None:
        """한도 확인과 차감을 한 번에 합니다.

        answer_chars 가 함수면 직전에 센 값으로 먼저 보고, 모자랄 때만 불러 다시 셉니다.
        가구 상담은 답 글자를 DB 에서 세므로 문장마다 부르면 첫소리가 그만큼 늦어집니다.
        """
        if callable(answer_chars):
            if self._take(session, self._answered.get(session, 0), chars):
                return
            answer_chars = answer_chars()
        if not self._take(session, answer_chars, chars):
            raise BudgetExceeded("이 상담의 음성 합성 한도에 도달했습니다.", 30)

    def _take(self, session: str, answer_chars: int, chars: int) -> bool:
        with self._lock:
            used = self._used.get(session, 0)
            if self.max_chars is not None and used + chars > self.max_chars:
                raise BudgetExceeded(
                    "오늘 서버 음성으로 읽을 수 있는 글자를 다 썼습니다. 브라우저 음성으로 읽습니다.",
                    3600,
                )
            self._answered[session] = answer_chars
            allowed = (answer_chars + self._granted.get(session, 0)) * self.ratio + self.base_chars
            fits = used + chars <= allowed
            if fits:
                self._used[session] = used + chars
            self._remember(session)
            return fits

    def _remember(self, session: str) -> None:
        self._used.setdefault(session, 0)
        self._used.move_to_end(session)
        while len(self._used) > self.max_sessions:
            old, _ = self._used.popitem(last=False)
            self._hits.pop(old, None)
            self._granted.pop(old, None)
            self._answered.pop(old, None)


def closing_connection(path: Path) -> closing[sqlite3.Connection]:
    return closing(sqlite3.connect(path, timeout=5, isolation_level=None))
