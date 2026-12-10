// 원형 테이블(2026-12-03 사용자 결정): 사람(최종 결정자)은 센터장 위에 따로, 둘레에 4개 부서.
// 단계(Step)를 한 칸씩 켜서 누가 무엇을 했는지 해설하고, 오른쪽 목록이 그 기록(로그)이다.
import { useEffect, useState } from "react";
import type { NodeKey, PathKey, Step } from "../homeData";

type Point = [number, number];

// viewBox 600x400. 둘레 타원: 가운데 (300,215), 가로 반지름 215, 세로 반지름 120.
const CX = 300,
  CY = 215,
  RX = 215,
  RY = 120;
const onRing = (deg: number): Point => {
  const a = (deg * Math.PI) / 180;
  return [CX + RX * Math.cos(a), CY + RY * Math.sin(a)];
};

const DEPT_NODES: Record<Exclude<NodeKey, "center" | "human">, { name: string; at: Point }> = {
  cs: { name: "상담·클레임", at: onRing(200) },
  sales: { name: "판매·고객관리", at: onRing(340) },
  stock: { name: "재고", at: onRing(40) },
  doc: { name: "서류·경영", at: onRing(140) },
};
const HUMAN: Point = [300, 30];

const ring =
  (from: number, to: number) =>
  (t: number): Point =>
    onRing(from + (to - from) * t);
const bend =
  (p0: Point, p1: Point, p2: Point) =>
  (t: number): Point =>
    [0, 1].map((i) => (1 - t) * (1 - t) * p0[i] + 2 * (1 - t) * t * p1[i] + t * t * p2[i]) as Point;

const PATHS: Record<PathKey, { at: (t: number) => Point; color: string; count: number }> = {
  plan: { at: bend([352, 205], [410, 180], [440, 178]), color: "#1b64da", count: 3 },
  pass: { at: ring(-6, 26), color: "#1b64da", count: 5 },
  po: { at: bend([525, 262], [585, 95], [372, 32]), color: "#b06000", count: 7 },
  hold: { at: bend([470, 140], [440, 70], [372, 40]), color: "#b3141d", count: 5 },
  abuse: { at: bend([130, 140], [160, 70], [228, 40]), color: "#b3141d", count: 5 },
};

const pct = ([x, y]: Point) => ({ left: `${x / 6}%`, top: `${y / 4}%` });
const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export function Briefing({
  steps,
  coreLabel = "처리 흐름",
  empty = "기록이 없습니다.",
  children,
}: {
  steps: Step[];
  coreLabel?: string;
  empty?: string;
  children?: React.ReactNode;
}) {
  const last = Math.max(steps.length - 1, 0);
  const [at, setAt] = useState(() => (calm() ? last : 0));
  const [playing, setPlaying] = useState(() => !calm());
  const index = Math.min(at, last);

  useEffect(() => {
    if (!playing || steps.length < 2) return;
    const timer = window.setTimeout(
      () => setAt(index >= last ? 0 : index + 1),
      index >= last ? 4500 : 2000,
    );
    return () => window.clearTimeout(timer);
  }, [playing, index, last, steps.length]);

  const seen = steps.slice(0, index + 1);
  const now = steps[index];

  const state = (key: NodeKey, fallback: string) => {
    let tone = "",
      result = fallback;
    for (const s of seen) {
      if (s.node === key) {
        tone = s.tone;
        result = s.result;
      }
      if (key === "human" && s.toHuman) {
        tone = s.tone;
        result = s.toHuman;
      }
    }
    const active = Boolean(now && (now.node === key || (key === "human" && Boolean(now.toHuman))));
    return { tone, result, active };
  };
  const core = state("center", "");

  return (
    <div className="bbody">
      <div className="loopwrap">
        <div className="loop">
          <svg viewBox="0 0 600 400" aria-hidden="true">
            <ellipse className="track" cx={CX} cy={CY} rx={RX} ry={RY} />
            <line className="boss-line" x1="300" y1="52" x2="300" y2="168" />
            {(Object.keys(PATHS) as PathKey[]).map((key) => {
              const path = PATHS[key];
              const lit = seen.some((s) => s.path === key);
              return (
                <g
                  key={key}
                  className={`way${lit ? " lit" : ""}${now?.path === key && playing ? " now" : ""}`}
                  style={{ "--c": path.color } as React.CSSProperties}
                >
                  {Array.from({ length: path.count }, (_, i) => {
                    const t = (i + 0.5) / path.count;
                    const a = path.at(t - 0.01),
                      b = path.at(t + 0.01),
                      m = path.at(t);
                    const deg = (Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI;
                    return (
                      <g
                        key={i}
                        transform={`translate(${m[0].toFixed(1)} ${m[1].toFixed(1)}) rotate(${deg.toFixed(1)})`}
                      >
                        <path
                          className="chev"
                          style={{ "--i": i } as React.CSSProperties}
                          d="M-5 -9L5 0L-5 9"
                        />
                      </g>
                    );
                  })}
                </g>
              );
            })}
          </svg>
          <div
            className={`core${core.active ? " cur" : ""}`}
            style={{ ...pct([CX, CY]), left: "50%" }}
          >
            <b>센터장</b>
            <span>
              {steps.length ? (
                <>
                  {coreLabel}
                  <strong>
                    {index + 1}/{steps.length}
                  </strong>
                </>
              ) : (
                "대기"
              )}
            </span>
          </div>
          {(() => {
            const h = state("human", "최종 결정");
            return (
              <div
                className={`who boss${h.tone ? ` on ${h.tone}` : ""}${h.active ? " cur" : ""}`}
                style={pct(HUMAN)}
              >
                <b>사람 (관리자)</b>
                <span>{h.result}</span>
              </div>
            );
          })()}
          {(Object.keys(DEPT_NODES) as (keyof typeof DEPT_NODES)[]).map((key) => {
            const node = DEPT_NODES[key];
            const s = state(key, "대기");
            return (
              <div
                key={key}
                className={`who${s.tone ? ` on ${s.tone}` : ""}${s.active ? " cur" : ""}`}
                style={pct(node.at)}
              >
                <b>{node.name}</b>
                <span>{s.result}</span>
              </div>
            );
          })}
        </div>
      </div>
      <div className="bside">
        {steps.length ? (
          <ol className="story">
            {steps.map((s, i) => (
              <li
                key={`${s.who}-${i}`}
                className={i === index ? "cur" : i < index ? "past" : "next"}
              >
                <button
                  type="button"
                  onClick={() => {
                    setPlaying(false);
                    setAt(i);
                  }}
                >
                  <i />
                  <span>
                    <small>{s.who}</small>
                    {s.text}
                  </span>
                </button>
              </li>
            ))}
          </ol>
        ) : (
          <p className="bempty">{empty}</p>
        )}
        {steps.length > 1 && (
          <button
            type="button"
            className="bplay"
            onClick={() => {
              if (!playing) setAt(0);
              setPlaying(!playing);
            }}
          >
            {playing ? "일시정지" : "다시 보기"}
          </button>
        )}
        {children}
      </div>
    </div>
  );
}
