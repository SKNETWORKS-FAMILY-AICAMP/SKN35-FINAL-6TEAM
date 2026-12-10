// 떠 있는 시연 패널 (팀 목업과 같은 자리: 오른쪽 아래). 어느 화면에서든 가상 손님 상담을 흘리면
// 접수 → 전달 → 분류 → 부서 배정이 SSE 로 모든 화면에 함께 반영된다.
// 기본은 'AI 끔'(로컬 규칙, 즉시·과금 없음). AI 켬은 OpenAI 를 불러 한 건에 수십 초·소액 과금.
import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { TYPE_LABEL } from "./format";
import type { TicketType } from "./types";

interface Scenario {
  key: string;
  label: string;
  expected: TicketType;
}

const AUTO_SET = ["dead_on_arrival", "profanity", "bulk_purchase", "angry_claim", "boot_failure"];

export function DemoPanel({
  toast,
  onError,
}: {
  toast: (text: string, tone?: "info" | "warn" | "bad") => void;
  onError: (e: unknown) => void;
}) {
  const [open, setOpen] = useState(() => {
    try {
      return window.localStorage.getItem("adm-demo-open") !== "0";
    } catch {
      return true;
    }
  });
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [info, setInfo] = useState<{ ai_available: boolean; model: string | null }>({
    ai_available: false,
    model: null,
  });
  const [ai, setAi] = useState(false);
  const [speed, setSpeed] = useState<"fast" | "normal">("fast");
  const [running, setRunning] = useState<string[]>([]);
  const [auto, setAuto] = useState(false);
  const timers = useRef<number[]>([]);

  useEffect(() => {
    api.get<Scenario[]>("/api/admin/demo/scenarios").then(setScenarios).catch(onError);
    api
      .get<{ ai_available: boolean; model: string | null }>("/api/admin/demo/info")
      .then(setInfo)
      .catch(() => undefined);
    const pending = timers.current;
    return () => pending.forEach((t) => window.clearTimeout(t));
  }, [onError]);

  useEffect(() => {
    try {
      window.localStorage.setItem("adm-demo-open", open ? "1" : "0");
    } catch {
      /* 저장소를 못 써도 패널은 동작 */
    }
  }, [open]);

  async function run(s: Scenario, quiet = false) {
    setRunning((r) => [...r, s.key]);
    try {
      await api.post("/api/admin/demo/run", { scenario: s.key, ai, speed });
      if (!quiet) toast(`시연 시작: ${s.label}${ai ? " (AI 사용)" : ""}`);
    } catch (e) {
      onError(e);
    } finally {
      timers.current.push(
        window.setTimeout(() => setRunning((r) => r.filter((k) => k !== s.key)), ai ? 20000 : 4000),
      );
    }
  }

  function runAll() {
    const list = AUTO_SET.map((key) => scenarios.find((s) => s.key === key)).filter(
      (s): s is Scenario => Boolean(s),
    );
    setAuto(true);
    toast(`전체 시나리오 자동 재생: ${list.length}건을 차례로 흘립니다.`);
    list.forEach((s, i) =>
      timers.current.push(
        window.setTimeout(() => run(s, true), i * (speed === "fast" ? 3500 : 9000)),
      ),
    );
    timers.current.push(
      window.setTimeout(() => setAuto(false), list.length * (speed === "fast" ? 3500 : 9000)),
    );
  }

  if (!open) {
    return (
      <button type="button" className="adm-demo-fab" onClick={() => setOpen(true)}>
        ▶ 시연 패널
      </button>
    );
  }
  return (
    <aside className="adm-demo-panel" aria-label="시연 패널">
      <header>
        <b>시연 패널</b>
        <button
          type="button"
          className="adm-icon-btn"
          onClick={() => setOpen(false)}
          aria-label="시연 패널 접기"
        >
          ▾
        </button>
      </header>
      <p className="adm-muted">가상 손님 상담을 흘리면 모든 화면에 실시간으로 반영됩니다.</p>
      <div className="adm-demo-list">
        {scenarios.map((s) => (
          <button
            key={s.key}
            type="button"
            disabled={running.includes(s.key)}
            onClick={() => run(s)}
          >
            <span>{s.label.replace(/\s*\(.*\)$/, "")}</span>
            <small>{TYPE_LABEL[s.expected]}</small>
          </button>
        ))}
      </div>
      <button
        type="button"
        className="adm-btn is-primary is-block"
        disabled={auto || !scenarios.length}
        onClick={runAll}
      >
        {auto ? "자동 재생 중…" : "▶ 전체 시나리오 자동 재생"}
      </button>
      <div className="adm-demo-options">
        <label
          className="adm-check"
          title={
            info.ai_available
              ? `OpenAI ${info.model} 사용`
              : "OPENAI_API_KEY 가 없어 로컬 규칙만 씁니다"
          }
        >
          <input
            type="checkbox"
            checked={ai}
            disabled={!info.ai_available}
            onChange={(e) => setAi(e.target.checked)}
          />
          AI 에이전트 사용
        </label>
        <div className="adm-seg" role="group" aria-label="속도">
          <button
            type="button"
            className={speed === "fast" ? "is-active" : ""}
            onClick={() => setSpeed("fast")}
          >
            빠르게
          </button>
          <button
            type="button"
            className={speed === "normal" ? "is-active" : ""}
            onClick={() => setSpeed("normal")}
          >
            보통
          </button>
        </div>
      </div>
      <p className={`adm-demo-note ${ai ? "is-warn" : ""}`}>
        {ai
          ? `⚠ OpenAI(${info.model}) 호출 — 한 건에 수십 초, 소액 과금`
          : "AI 끔: 로컬 규칙으로 즉시 처리 (과금 없음)"}
      </p>
    </aside>
  );
}
