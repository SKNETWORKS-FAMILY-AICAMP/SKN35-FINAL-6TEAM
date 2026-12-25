"""Persist signed-in PC consultations and optionally record workflow telemetry."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from dotenv import dotenv_values

if TYPE_CHECKING:
    from app.events.service import SessionEventLog
    from app.recorder.writer import Writer

_ENV_PATH = Path(__file__).resolve().parents[3] / ".env"
_LOG = logging.getLogger(__name__)


def create_writer() -> Writer | None:
    try:
        settings = {**dotenv_values(_ENV_PATH, interpolate=False), **os.environ}
    except OSError, UnicodeError:
        _LOG.warning("Consultation recorder settings are unavailable")
        return None
    if (settings.get("BUILDWISE_RECORDER") or "").strip().lower() != "on":
        return None

    from app.recorder.writer import Writer

    traffic = (settings.get("BUILDWISE_RECORDER_TRAFFIC") or "test").strip().lower()
    return Writer(
        traffic="live" if traffic == "live" else "test",
        open_issues=(settings.get("BUILDWISE_RECORDER_ISSUES") or "").strip() == "1",
    )


def attach(log: SessionEventLog, writer: Writer | None, *, traffic_header: str | None) -> None:
    """Record a new session, then copy its events in the same sequence as the in-memory log."""
    if writer is None:
        return

    kind = "test" if (traffic_header or "").strip().lower() == "test" else writer.traffic

    def sink(operation: str, build: Callable[[], Any]) -> bool:
        try:
            return writer.put(operation, log.company_id, log.id, build())
        except Exception:
            writer.count_failure()
            return False

    if sink("session", lambda: {"traffic": kind, "customer_id": log.customer_id}):
        log.record = sink


def attach_customer(
    log: SessionEventLog, writer: Writer | None, *, traffic_header: str | None
) -> None:
    from app.recorder.writer import Writer

    if writer is not None:
        traffic = writer.traffic
    else:
        settings = {**dotenv_values(_ENV_PATH, interpolate=False), **os.environ}
        traffic = (settings.get("BUILDWISE_RECORDER_TRAFFIC") or "test").strip().lower()
    kind = (
        "live" if traffic == "live" and (traffic_header or "").strip().lower() != "test" else "test"
    )

    def record(operation, build):
        if operation in {"session", "messages", "requirements", "close"}:
            Writer.write_customer_record(operation, log.company_id, log.id, build())
            return True
        if writer:
            return writer.put(operation, log.company_id, log.id, build())
        return False

    record("session", lambda: {"traffic": kind, "customer_id": log.customer_id})
    log.record = record


def _put(log: SessionEventLog, kind: str, build: Callable[[], Any]) -> None:
    if log.record is not None:
        log.record(kind, build)


def requirements(log: SessionEventLog, survey: Any) -> None:
    _put(
        log,
        "requirements",
        lambda: {
            "version": log.current_requirement_version,
            "survey": survey.model_dump(mode="json"),
        },
    )


def messages(log: SessionEventLog, items: list[Any], *, channel: str = "text") -> None:
    _put(
        log,
        "messages",
        lambda: [
            {
                "role": item.role,
                "channel": channel,
                "content": item.content,
                "created_at": item.created_at,
            }
            for item in items
        ],
    )


def validation(log: SessionEventLog, result: Any) -> None:
    _put(log, "validation", lambda: result.model_dump(mode="json"))


def quote(log: SessionEventLog, draft: Any) -> None:
    _put(
        log,
        "quote",
        lambda: {
            "requirement_version": log.current_requirement_version,
            "draft": draft.model_dump(mode="json"),
        },
    )
