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
}) {
  const [lines, setLines] = useState<ChatLine[] | null>(null);
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const { data } = useData(() => api.get<ChatLine[]>(`${path}/chat`), [tick], onError);
  const shown = lines ?? data ?? [];
  const log = useRef<HTMLOListElement>(null);

  const ask = async (text: string) => {
    const word = text.trim();
    if (!word || busy) return;
    setBusy(true);
    try {
      setLines(await api.post<ChatLine[]>(`${path}/ask`, { question: word, period }));
      setSaid("");
    } catch (e) {
      onError(e);
      toast("AI 가 답하지 못했습니다.");
    } finally {
      setBusy(false);
    }
  };

  // '›' 로 항목이 넘어오면 펼치고 바로 묻는다. 같은 항목을 두 번 보내지 않는다.
  const sent = useRef<string>("");
  useEffect(() => {
    if (topic && topic.question !== sent.current) {
      sent.current = topic.question;
      setOpen(true);
      void ask(topic.question);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [topic]);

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
        {topic && <Chip tone="blue">{topic.label}</Chip>}
        <span className="slchatpeek">{peek}</span>
        <em>{open ? "접기 ▼" : "펼치기 ▲"}</em>
      </button>
      {!open ? null : (
        <>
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
