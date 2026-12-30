// 화면 바닥에 붙는 에이전트 띠 (2026-12-28 사용자 지시).
//
// 평소에는 한 줄만 차지하고, 물을 때만 펼쳐 자리를 쓴다. 표·카드 끝의 '›' 나
// 제안 목록에서 질문이 들어오면 저절로 펼쳐지며 답이 붙는다.
// 묻지 않으면 AI 를 부르지 않으므로 화면만 열어 두면 요금이 들지 않는다.
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { Chip } from "./v2";
import { when } from "../format";
import type { ChatLine } from "../types";
import { useData } from "../useData";

/** 항목 하나를 에이전트에게 넘길 때 쓰는 꾸러미 */
export type Topic = { label: string; question: string };
export type AskFn = (topic: Topic) => void;

/** 표나 카드 끝에 붙는 '자세히' 단추. 누르면 띠가 열리며 그 항목을 풀어 준다. */
export function More({ ask, label, question }: { ask: AskFn; label: string; question: string }) {
  return (
    <button
      type="button"
      className="askmore"
      title={`${label} 자세히 보기`}
      aria-label={`${label} 자세히 보기`}
      onClick={() => ask({ label, question })}
    >
      <span aria-hidden="true">›</span>
    </button>
  );
}

export function AgentBar({
  title,
  path,
  period,
  intro,
  hints,
  onError,
  toast,
  tick,
  topic,
  onClearTopic,
  notice,
  read,
  send,
}: {
  /** 띠에 적는 이름 */
  title: string;
  /** 주소 앞부분. `${path}/chat` 으로 읽고 `${path}/ask` 로 묻는다 */
  path: string;
  /** 화면에서 보고 있는 기간. 같은 기간 숫자로 답하게 함께 보낸다 */
  period: string;
  /** 아직 주고받은 말이 없을 때 띄우는 안내 */
  intro: string;
  /** 눌러서 바로 보낼 수 있는 물음. 항목을 보는 중이면 그에 맞게 바뀐다 */
  hints: (topic: Topic | null) => string[];
  onError: (e: unknown) => void;
  toast: (m: string) => void;
  tick: number;
  topic: Topic | null;
  onClearTopic: () => void;
  /**
   * 먼저 처리할 일이 있을 때 띠가 저절로 펼쳐지며 맨 위에 뜨는 알림 (2026-12-30 사용자 요청).
   * AI 를 부르지 않으므로 화면만 열어 두면 요금이 들지 않는다.
   */
  notice?: { text: string; label: string; onAct: () => void } | null;
  /**
   * 주소 모양이 다른 화면이 쓰는 통로 (2026-12-30). 넘기지 않으면 `${path}/chat`·
   * `${path}/ask` 를 쓴다. 상담 관리처럼 이미 받아 둔 말이 있거나 보내는 칸 이름이
   * 다른 곳만 넘긴다.
   */
  read?: () => Promise<ChatLine[]>;
  send?: (question: string) => Promise<ChatLine[]>;
}) {
  const [lines, setLines] = useState<ChatLine[] | null>(null);
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(Boolean(notice));
  const { data } = useData(
    () => (read ? read() : api.get<ChatLine[]>(`${path}/chat`)),
    [tick],
    onError,
  );
  const shown = lines ?? data ?? [];
  const log = useRef<HTMLOListElement>(null);

  const ask = async (text: string) => {
    const word = text.trim();
    if (!word || busy) return;
    setBusy(true);
    try {
      setLines(
        send
          ? await send(word)
          : await api.post<ChatLine[]>(`${path}/ask`, { question: word, period }),
      );
      setSaid("");
    } catch (e) {
      onError(e);
      toast("AI 가 답하지 못했습니다.");
    } finally {
      setBusy(false);
    }
  };

  // '›' 로 항목이 넘어오면 펼치고 바로 묻는다. 같은 항목을 두 번 보내지 않는다.
  // 물음이 비어 있으면 펼치기만 한다 — 이미 다른 곳에서 보낸 말을 띠에서 이어 볼 때다.
  const sent = useRef<string>("");
  useEffect(() => {
    if (!topic) return;
    const key = `${topic.label}\u0000${topic.question}`;
    if (key === sent.current) return;
    sent.current = key;
    setOpen(true);
    if (topic.question.trim()) void ask(topic.question);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [topic]);

  // 먼저 처리할 일이 생기면 띠를 펼쳐 알린다 (묻지는 않는다)
  const noticed = useRef(false);
  useEffect(() => {
    if (notice && !noticed.current) {
      noticed.current = true;
      setOpen(true);
    }
    if (!notice) noticed.current = false;
  }, [notice]);

  // 말이 늘면 마지막 줄이 보이게 내린다
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [shown.length, busy, open]);

  const lastAi = [...shown].reverse().find((c) => c.role === "ai");
  const peek = busy
    ? "숫자를 보는 중…"
    : lastAi
      ? lastAi.body.replace(/\s+/g, " ").slice(0, 70)
      : "표·카드 끝의 › 를 누르거나 바로 물어보세요";

  return (
    <section className={`box cuchat slchat${open ? " on" : ""}`} aria-label={title}>
      <button
        type="button"
        className="slchatbar"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <b>{title}</b>
        {notice && <Chip tone="amber">먼저 처리</Chip>}
        {topic && <Chip tone="blue">{topic.label}</Chip>}
        <span className="slchatpeek">{peek}</span>
        <em>{open ? "접기 ▼" : "펼치기 ▲"}</em>
      </button>
      {!open ? null : (
        <>
          {notice && (
            <p className="slchatnotice">
              <span>{notice.text}</span>
              <button type="button" className="act is-main" onClick={notice.onAct}>
                {notice.label}
              </button>
            </p>
          )}
          {topic && (
            <p className="slchattopic">
              <b>{topic.label}</b> 을(를) 보는 중입니다.{" "}
              <button type="button" className="lnk" onClick={onClearTopic}>
                전체로
              </button>
            </p>
          )}
          <ol className="cuchatlog" ref={log}>
            {shown.map((c) => (
              <li key={c.chat_id} className={c.role}>
                <b>{c.role === "ai" ? "에이전트" : c.said_by}</b>
                <p>{c.body}</p>
                <small>{when(c.said_at)}</small>
              </li>
            ))}
            {!shown.length && !busy && (
              <li className="ai">
                <b>에이전트</b>
                <p>{intro}</p>
              </li>
            )}
            {busy && (
              <li className="ai">
                <b>에이전트</b>
                <p>숫자를 보는 중…</p>
              </li>
            )}
          </ol>
          <div className="cuhints">
            {hints(topic).map((h) => (
              <button
                type="button"
                key={h}
                className="pick"
                disabled={busy}
                onClick={() => void ask(h)}
              >
                {h}
              </button>
            ))}
          </div>
          <div className="cunote">
            <input
              value={said}
              maxLength={1000}
              placeholder={topic ? `${topic.label}에 대해 이어서 물어보세요` : "에이전트에게 묻기"}
              aria-label="에이전트에게 묻기"
              disabled={busy}
              onChange={(e) => setSaid(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") void ask(said);
              }}
            />
            <button
              type="button"
              className="act"
              disabled={busy || !said.trim()}
              onClick={() => void ask(said)}
            >
              보내기
            </button>
          </div>
        </>
      )}
    </section>
  );
}

/** 화면마다 다른 물음 보기. 센터장 띠가 쓴다. */
const CENTER_HINTS: Record<string, string[]> = {
  runs: [
    "오늘 어드민에서 무슨 일이 있었나요?",
    "요즘 가장 자주 일어난 작업은 무엇인가요?",
    "눈여겨볼 기록이 있나요?",
  ],
  documents: [
    "지금 올라온 정책 문서로 상담을 덮을 수 있나요?",
    "빠진 정책 문서가 있을까요?",
    "문서를 어떻게 나눠 두면 좋을까요?",
  ],
  worktime: [
    "제 업무 시각을 어떻게 잡으면 좋을까요?",
    "종료 브리핑은 언제 받는 게 좋을까요?",
    "오늘 남은 일이 무엇인가요?",
  ],
  home: ["지금 무엇부터 보면 될까요?", "오늘 급한 일이 있나요?", "어제와 달라진 점은 무엇인가요?"],
  orders: [
    "지금 처리할 입고 건이 있나요?",
    "서류가 안 맞는 거래가 있나요?",
    "지급을 막아 둔 거래는 왜 그런가요?",
  ],
};

/**
 * 운영 관리 화면들이 함께 쓰는 센터장 띠 (2026-12-30 사용자 지시).
 *
 * 부서 에이전트를 따로 만들지 않고 센터장에게 바로 묻는다. 자리와 모양은
 * 다른 화면의 에이전트와 같다. 묻지 않으면 AI 를 부르지 않는다.
 */
export function CenterBar({
  area,
  title,
  intro,
  tick,
  toast,
  onError,
  topic = null,
  onClearTopic,
}: {
  /** 어느 화면인지. 백엔드 service.CENTER_BAR_AREAS 의 열쇠와 같아야 한다 */
  area: "runs" | "documents" | "worktime" | "home" | "orders";
  title?: string;
  intro?: string;
  tick: number;
  toast: (m: string) => void;
  onError: (e: unknown) => void;
  topic?: Topic | null;
  onClearTopic?: () => void;
}) {
  return (
    <div className="slchatwrap">
      <AgentBar
        title={title ?? "센터장"}
        path="/api/admin/center/bar"
        period={area}
        intro={intro ?? "이 화면을 함께 봅니다. 궁금한 것을 물어보세요."}
        hints={() => CENTER_HINTS[area] ?? []}
        onError={onError}
        toast={toast}
        tick={tick}
        topic={topic}
        onClearTopic={onClearTopic ?? (() => {})}
      />
    </div>
  );
}

/**
 * 발주·입고 화면의 에이전트 띠 (2026-12-30 사용자 지시).
 *
 * 센터장이 아니라 이 일을 맡은 담당으로 답한다 — 백엔드가 보는_화면을 보고
 * 발주·입고 담당으로 말한다. 자리와 모양은 다른 화면의 에이전트와 같다.
 */
export function OrdersBar(props: {
  tick: number;
  toast: (m: string) => void;
  onError: (e: unknown) => void;
  topic?: Topic | null;
  onClearTopic?: () => void;
}) {
  return (
    <CenterBar
      area="orders"
      title="발주·입고 에이전트"
      intro="발주서와 입고 서류를 함께 봅니다. 표·카드 끝의 › 를 누르거나 바로 물어보세요."
      {...props}
    />
  );
}
