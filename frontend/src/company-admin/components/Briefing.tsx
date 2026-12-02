// 원형 브리핑(시안 v17): 담당들이 원 위에 있고, 지금까지의 처리를 한 단계씩 켠다.
import { useEffect, useState } from "react";
import type { NodeKey, PathKey, Step } from "../homeData";

const NODES: Record<NodeKey, { name: string; x: number; y: number }> = {
  doc: { name: "서류·경영", x: 300, y: 48 },
  sales: { name: "판매", x: 505, y: 154 },
  stock: { name: "재고", x: 427, y: 324 },
  human: { name: "사람", x: 173, y: 324 },
  cs: { name: "상담·클레임", x: 95, y: 154 },
};

type Point = [number, number];
const ring =
  (from: number, to: number) =>
  (t: number): Point => {
    const a = ((from + (to - from) * t) * Math.PI) / 180;
    return [300 + 215 * Math.cos(a), 200 + 152 * Math.sin(a)];
  };
const bend =
  (p0: Point, p1: Point, p2: Point) =>
  (t: number): Point =>
    [0, 1].map((i) => (1 - t) * (1 - t) * p0[i] + 2 * (1 - t) * t * p1[i] + t * t * p2[i]) as Point;

const PATHS: Record<PathKey, { at: (t: number) => Point; color: string; count: number }> = {
  plan: { at: ring(-70, -34), color: "#1b64da", count: 5 },
  pass: { at: ring(-2, 37), color: "#1b64da", count: 5 },
  po: { at: ring(72, 108), color: "#b06000", count: 6 },
  abuse: { at: ring(177, 143), color: "#b3141d", count: 5 },
  hold: { at: bend([436, 175], [330, 262], [234, 294]), color: "#b3141d", count: 9 },
};

const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export function Briefing({ steps, children }: { steps: Step[]; children?: React.ReactNode }) {
  const last = Math.max(steps.length - 1, 0);
  const [at, setAt] = useState(() => (calm() ? last : 0));
  const [playing, setPlaying] = useState(() => !calm());
  const index = Math.min(at, last);

  useEffect(() => {
    if (!playing || steps.length < 2) return;
    const timer = window.setTimeout(
      () => setAt(index >= last ? 0 : index + 1),
      index >= last ? 4500 : 2200,
    );
    return () => window.clearTimeout(timer);
  }, [playing, index, last, steps.length]);

  const seen = steps.slice(0, index + 1);
  const now = steps[index];

  return (
    <div className="bbody">
      <div className="loopwrap">
        <div className="loop">
          <svg id="loopSvg" viewBox="0 0 600 400" aria-hidden="true">
            <ellipse className="track" cx="300" cy="200" rx="215" ry="152" />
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
          <div className="core">
            <b>센터장</b>
            <span>
              {steps.length ? (
                <>
                  처리 흐름
                  <strong>
                    {index + 1}/{steps.length}
                  </strong>
                </>
              ) : (
                "기록 없음"
              )}
            </span>
          </div>
          {(Object.keys(NODES) as NodeKey[]).map((key) => {
            const node = NODES[key];
            let tone = "",
              result = "대기";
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
            const active = now && (now.node === key || (key === "human" && Boolean(now.toHuman)));
            return (
              <div
                key={key}
                className={`who${tone ? ` on ${tone}` : ""}${active ? " cur" : ""}`}
                style={{ left: `${node.x / 6}%`, top: `${node.y / 4}%` }}
              >
                <b>{node.name}</b>
                <span>{result}</span>
              </div>
            );
          })}
        </div>
      </div>
      <div className="bside">
        {steps.length ? (
          <ol id="story">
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
          <p className="bempty">
            오늘 실행한 업무 기록이 없습니다. 결제 견적 처리가 실행되면 여기에 순서대로 나옵니다.
          </p>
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
