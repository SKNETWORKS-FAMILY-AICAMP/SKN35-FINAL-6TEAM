"""Consultation recorder: copies the in-memory guest consultation into the shared DB tables.

Off by default (`BUILDWISE_RECORDER=off`). When on, request threads only put small records on a
bounded queue; one writer thread writes them to the 012/013 tables. A slow or failing DB never
blocks or fails the customer's request. Lost records (queue full, restart) are counted and shown
to the administrator instead of being hidden.

Settings
- BUILDWISE_RECORDER=off|on
- BUILDWISE_RECORDER_TRAFFIC=test|live   (default test; only a deployment should say live)
- BUILDWISE_RECORDER_ISSUES=0|1          (open an issue when a run fails with a server error)
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any

from dotenv import dotenv_values

if TYPE_CHECKING:
    from app.events.service import SessionEventLog
    from app.recorder.writer import Writer

_ENV_PATH = Path(__file__).resolve().parents[3] / ".env"
_writer: Writer | None = None
_loaded = False
_load_lock = Lock()


def _settings() -> dict[str, str]:
    values = {**dotenv_values(_ENV_PATH, interpolate=False), **os.environ}
    return {
        key: str(value or "")
        for key, value in values.items()
        if key.startswith("BUILDWISE_RECORDER")
    }


def current_writer() -> Writer | None:
    """The process writer, or None when recording is off or its settings cannot be read."""
    global _writer, _loaded
    if _loaded:
        return _writer
    with _load_lock:
        if not _loaded:
            try:
                settings = _settings()
                if settings.get("BUILDWISE_RECORDER", "off").strip().lower() == "on":
                    from app.recorder.writer import Writer

                    traffic = settings.get("BUILDWISE_RECORDER_TRAFFIC", "test").strip().lower()
                    _writer = Writer(
                        traffic="live" if traffic == "live" else "test",
                        open_issues=settings.get("BUILDWISE_RECORDER_ISSUES", "0").strip() == "1",
                    )
            except Exception:
                # A broken setting turns recording off. It never stops a consultation.
                _writer = None
            _loaded = True
    return _writer


def configure(new_writer: Writer | None) -> None:
    """Tests and the app factory can swap the writer explicitly."""
    global _writer, _loaded
    with _load_lock:
        _writer, _loaded = new_writer, True


def status() -> dict[str, Any]:
    current = current_writer()
    return current.status() if current else {"enabled": False}


def _put(log: SessionEventLog, kind: str, build: Callable[[], Any]) -> None:
    """Build the record only when recording, and never let a failure reach the request."""
    if getattr(log, "sink", None) is None:
        return
    current = current_writer()
    if current is None:
        return
    try:
        current.put(kind, log.company_id, log.id, build())
    except Exception:
        current.count_failure()


def attach(log: SessionEventLog, *, traffic_header: str | None = None) -> None:
    """Start recording a new guest session. Must be called right after it is created."""
    current = current_writer()
    if current is None:
        return
    try:
        kind = "test" if (traffic_header or "").strip().lower() == "test" else current.traffic
        current.put("session", log.company_id, log.id, {"traffic": kind})
    except Exception:
        current.count_failure()
        return

    def sink(event) -> None:
        try:
            current.put("event", log.company_id, log.id, event)
        except Exception:
            current.count_failure()

    log.sink = sink


def requirements(log: SessionEventLog, survey: Any) -> None:
    _put(log, "requirements", lambda: survey.model_dump(mode="json"))


def messages(log: SessionEventLog, items: list[Any], *, channel: str = "text") -> None:
    def build():
        return [
            {
                "role": item.role,
                "channel": channel,
                "content": item.content,
                "created_at": item.created_at,
                "sources": len(getattr(item, "sources", []) or []),
            }
            for item in items
        ]

    _put(log, "messages", build)


def validation(log: SessionEventLog, result: Any) -> None:
    _put(
        log,
        "validation",
        lambda: {"validation": result.model_dump(mode="json"), "quote_id": None},
    )


def quote(log: SessionEventLog, draft: Any) -> None:
    _put(log, "quote", lambda: draft.model_dump(mode="json"))
