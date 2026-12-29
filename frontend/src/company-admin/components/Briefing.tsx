// 처리 현황 조직도(2026-12-23 사용자 결정): 맨 위 센터장, 아래 4개 부서.
// 관리자가 요청한 건이 있을 때만 움직인다. 지금까지 온 단계(reached)까지 한 칸씩 켜고 거기서 멈춘다.
import { Say } from "../ui";
import { useEffect, useState } from "react";
import type { DeptKey, FlowKey, NodeKey, Step, Tone } from "../homeData";

const DEPTS: [DeptKey, string][] = [
  ["cs", "고객 관리"],
  ["sales", "판매 관리"],
  ["stock", "재고 관리"],
  ["doc", "운영 관리"],
];
/** 부서 사이 화살표. 기록이 남는 흐름만 둔다(운영 관리은 아직 주고받는 기록이 없다). */
const BETWEEN: Partial<Record<DeptKey, FlowKey>> = { cs: "cs>sales", sales: "sales>stock" };
/** 부서 칸 아래에 붙는 요약: 하는 일 한 줄과 지금 상황 */
export interface DeptNote {
  job: string;
  facts: string[];
}
const COLOR: Record<Tone, string> = {
  blue: "#1b64da",
  red: "#b3141d",
  amber: "#b06000",
  green: "#16803c",
};
const DIR = { down: 90, up: -90, right: 0 } as const;

const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function Way({ dir, step, now }: { dir: keyof typeof DIR; step?: Step; now: boolean }) {
  const flat = dir === "right";
  return (
    <svg
      className={`way${step ? " lit" : ""}${now ? " now" : ""}`}
      style={{ "--c": step ? COLOR[step.tone] : undefined } as React.CSSProperties}
      viewBox={flat ? "0 0 54 24" : "0 0 24 54"}
      aria-hidden="true"
    >
      {[0, 1, 2].map((i) => {
        const along = 10 + (dir === "up" ? 2 - i : i) * 17;
        return (
          <g
            key={i}
            transform={`translate(${flat ? along : 12} ${flat ? 12 : along}) rotate(${DIR[dir]})`}
          >
            <path
              className="chev"
              style={{ "--i": i } as React.CSSProperties}
              d="M-4 -7L4 0L-4 7"
            />
          </g>
        );
      })}
    </svg>
  );
}

export function Briefing({
  steps,
  reached,
  notes,
  idle,
}: {
  steps: Step[];
  /** 지금까지 실제로 온 단계 번호 */
  reached: number;
  notes: Record<DeptKey, DeptNote>;
  idle: string;
}) {
  const [at, setAt] = useState(() => (calm() ? reached : 0));
  const index = Math.min(at, reached);
  const playing = steps.length > 0 && index < reached;

  useEffect(() => {
    if (!playing) return;
    const timer = window.setTimeout(() => setAt(index + 1), calm() ? 0 : 1800);
    return () => window.clearTimeout(timer);
  }, [playing, index]);

  const seen = steps.slice(0, index + 1);
  const now = steps[index];
  const flow = (key: FlowKey) => ({
    step: seen.filter((s) => s.flows.includes(key)).at(-1),
    now: Boolean(now?.flows.includes(key)) && index < steps.length - 1,
  });
  const box = (key: NodeKey, name: string) => {
    const step = seen.filter((s) => s.node === key).at(-1);
    const sent =
      key !== "center" &&
      seen.some((s) => s.flows.some((f) => f === `up:${key}` || f.startsWith(`${key}>`)));
    return (
      <div
        className={`who${step ? ` on ${step.tone}` : ""}${now?.node === key ? " cur" : ""}${key === "center" ? " boss" : ""}`}
      >
        <b>{name}</b>
        <span>{step?.result ?? (sent ? "전달함" : "대기")}</span>
      </div>
    );
  };

  return (
    <div className="bbody solo">
      <div className="org">
        <div className="bossrow">
          {box("center", "센터장")}
          {steps.length ? (
            <>
              <ol className="tasks" aria-label="이 건의 처리 순서">
                {steps.map((s, i) => {
                  const over = i < index || (i === index && i === steps.length - 1);
                  return (
                    <li
                      key={`${i}-${s.result}`}
                      className={over ? "done" : i === index ? "now" : "none"}
                    >
                      <b>
                        {i + 1}. {s.result}
                      </b>
                      <span>
                        {over ? "완료" : i > index ? "예정" : s.wait ? "기다리는 중" : "처리 중"}
                      </span>
                    </li>
                  );
                })}
              </ol>
              <p className="nowline" aria-live="polite">
                <b>{now?.who}</b> {now?.text}
              </p>
            </>
          ) : (
            <p className="nowline">{idle}</p>
          )}
        </div>
        <div className="branches">
          {DEPTS.map(([key, name]) => {
            const side = BETWEEN[key];
            return (
              <div key={key} className="branch">
                <div className="lanes">
                  <Way dir="down" {...flow(`down:${key}`)} />
                  <Way dir="up" {...flow(`up:${key}`)} />
                </div>
                <div className="node">
                  {box(key, name)}
                  {side && (
                    <span className="side">
                      <Way dir="right" {...flow(side)} />
                    </span>
                  )}
                </div>
                <div className="deptnote">
                  <p>{notes[key].job}</p>
                  <ul>
                    {notes[key].facts.map((fact) => (
                      <li key={fact}>{fact}</li>
                    ))}
                  </ul>
                </div>
              </div>
            );
          })}
        </div>
        <p className="orgkey">
          <Say>
            아래 화살표는 센터장이 맡긴 일, 위 화살표는 부서의 보고, 옆 화살표는 부서끼리 넘긴
            일입니다. 오간 기록이 있는 화살표만 색이 켜집니다.
          </Say>
        </p>
      </div>
    </div>
  );
}
