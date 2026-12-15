import { adminUrl } from "./api";
import { useEffect, useRef, useState } from "react";
import type { AdminEvent } from "./types";

export type StreamState = "connecting" | "live" | "retrying";

// 기업 단위 SSE(설계 8장). 받은 마지막 순번(seq) 다음부터만 받는다.
// 브라우저 EventSource 가 끊기면 Last-Event-ID 로 이어 받는다.
export function useAdminEvents(enabled: boolean, onEvent: (event: AdminEvent) => void) {
  const [state, setState] = useState<StreamState>("connecting");
  const handler = useRef(onEvent);
  useEffect(() => {
    handler.current = onEvent;
  }, [onEvent]);

  useEffect(() => {
    if (!enabled) return;
    let source: EventSource | null = null;
    let closed = false;
    let lastSeq = 0;
    let timer: number | undefined;

    function open() {
      source = new EventSource(adminUrl(`/api/admin/events/stream?after=${lastSeq}`));
      source.onopen = () => setState("live");
      source.onerror = () => {
        setState("retrying");
        source?.close();
        if (!closed) timer = window.setTimeout(open, 3000);
      };
      const receive = (message: MessageEvent<string>) => {
        const event = JSON.parse(message.data) as AdminEvent;
        if (event.seq <= lastSeq) return;
        lastSeq = event.seq;
        handler.current(event);
      };
      source.onmessage = receive;
      for (const type of [
        "consultation.started",
        "consultation.ended",
        "handoff.created",
        "ticket.created",
        "ticket.classified",
        "ticket.updated",
        "abuse.flagged",
        "quote.paid",
        "customer.blocked",
        "customer.unblocked",
        "document.indexed",
        "policy.updated",
        "staff.updated",
      ]) {
        source.addEventListener(type, receive as EventListener);
      }
    }

    // 처음 연결 전에 지금까지의 마지막 순번을 받아, 과거 기록을 다시 알림으로 띄우지 않는다.
    fetch(adminUrl("/api/admin/dashboard"), { credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : null))
      .then((data: { last_seq?: number } | null) => {
        lastSeq = data?.last_seq ?? 0;
        if (!closed) open();
      })
      .catch(() => {
        if (!closed) open();
      });

    return () => {
      closed = true;
      window.clearTimeout(timer);
      source?.close();
    };
  }, [enabled]);

  return state;
}
