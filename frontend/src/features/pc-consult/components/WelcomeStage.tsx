import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useRef,
  type CSSProperties,
  type PointerEvent,
} from "react";
import {
  AUTO_EVERY,
  INTERIOR_DETAILS,
  TEAMS,
  type Point,
  type TeamKey,
  type TeamStage,
} from "./teamStage";
import { WelcomeVisual } from "./WelcomeVisual";
import "./welcomeStage.css";

const WelcomeRoom = lazy(() => import("../../interior-consult/WelcomeRoom"));

/** 첫 화면 왼쪽 전체를 덮는 바탕색. 팀을 고르면 누른 자리에서 원으로 번진다 */
export function TeamField({ stage }: { stage: TeamStage }) {
  return (
    <div className="bw-field" aria-hidden="true">
      <i className="bw-field-base" data-team={stage.previous ?? "none"} />
      <i
        key={stage.wipe}
        className="bw-field-wipe"
        data-team={stage.selected}
        style={{ "--ox": `${stage.at.x}%`, "--oy": `${stage.at.y}%` } as CSSProperties}
      />
    </div>
  );
}

function PixelFace({ team }: { team: (typeof TEAMS)[number] }) {
  return (
    <svg
      className="bw-stage-avatar"
      viewBox="0 0 24 24"
      aria-hidden="true"
      shapeRendering="crispEdges"
    >
      <path d="M6 4h12v2h2v11h-2v2H6v-2H4V6h2Z" fill={team.hair} />
      <path d="M6 9h12v8h-2v3H8v-3H6Z" fill={team.skin} />
      <path d="M5 8V5h14v5h-5V8Z" fill={team.hair} />
      <path d="M8 11h2v2H8Zm6 0h2v2h-2Z" fill="#2d2f37" />
      <path d="M10 16h4v1h-4Z" fill="#b7866c" />
      <path d="M7 19h10v2h3v3H4v-3h3Z" fill="currentColor" />
      <path d="m9 19 3 2 3-2v3H9Z" fill="#f9f8f1" />
      {team.key === "consultation" && (
        <path
          d="M3 8h2v7H3Zm16 0h2v7h-2ZM4 5h2v3H4Zm2-2h12v2H6Zm12 2h2v3h-2Zm-1 10h3v2h-7v-2Z"
          fill="#555863"
        />
      )}
      {team.key === "design" && (
        <path d="M7 10h4v4H7Zm6 0h4v4h-4Zm-2 1h2v1h-2Z" fill="none" stroke="#6d6481" />
      )}
      {team.key === "quotation" && <path d="M19 5h3v12h-4v-5h1Z" fill={team.hair} />}
    </svg>
  );
}

/** 팀의 역할을 소개하는 장식 장면입니다. 실제 상담 진행이나 AgentEvent를 재현하지 않습니다. */
export function WelcomeStage({
  domain = "pc",
  stage,
}: {
  domain?: "pc" | "interior";
  stage: TeamStage;
}) {
  const { selected, paused, select, autoplay } = stage;
  const stageRef = useRef<HTMLElement>(null);
  const chips = useRef<Partial<Record<TeamKey, HTMLButtonElement | null>>>({});
  const current = TEAMS.find((team) => team.key === selected)!;

  /** 칩 가운데가 첫 화면 왼쪽 판의 어디쯤인지(%) */
  const originOf = useCallback((key: TeamKey): Point => {
    const chip = chips.current[key];
    const hero = chip?.closest(".pc-hero") ?? stageRef.current;
    if (!chip || !hero) return { x: 50, y: 80 };
    const c = chip.getBoundingClientRect();
    const h = hero.getBoundingClientRect();
    return {
      x: ((c.left + c.width / 2 - h.left) / h.width) * 100,
      y: ((c.top + c.height / 2 - h.top) / h.height) * 100,
    };
  }, []);

  const selectedRef = useRef(selected);
  selectedRef.current = selected;
  useEffect(() => {
    if (!autoplay) return;
    const id = window.setInterval(() => {
      if (!window.matchMedia("(min-width: 761px)").matches) return;
      const index = TEAMS.findIndex((team) => team.key === selectedRef.current);
      const next = TEAMS[(index + 1) % TEAMS.length].key;
      select(next, originOf(next), true);
    }, AUTO_EVERY);
    return () => window.clearInterval(id);
  }, [autoplay, select, originOf]);

  function resetTilt() {
    const style = stageRef.current?.style;
    style?.setProperty("--bw-px", "0");
    style?.setProperty("--bw-py", "0");
  }
  function tilt(event: PointerEvent<HTMLElement>) {
    if (
      paused ||
      event.pointerType !== "mouse" ||
      window.matchMedia("(prefers-reduced-motion: reduce)").matches ||
      !window.matchMedia("(min-width: 761px) and (hover: hover)").matches
    )
      return;
    const rect = event.currentTarget.getBoundingClientRect();
    const x = Math.max(-1, Math.min(1, ((event.clientX - rect.left) / rect.width) * 2 - 1));
    const y = Math.max(-1, Math.min(1, ((event.clientY - rect.top) / rect.height) * 2 - 1));
    const style = event.currentTarget.style;
    style.setProperty("--bw-px", x.toFixed(3));
    style.setProperty("--bw-py", y.toFixed(3));
  }

  return (
    <section
      ref={stageRef}
      className="bw-welcome-stage"
      aria-label="AI 팀 업무 소개"
      data-team={selected}
      data-motion={paused ? "paused" : "playing"}
      onPointerMove={tilt}
      onPointerLeave={resetTilt}
    >
      <div className="bw-stage-canvas">
        <div className="bw-stage-word" aria-hidden="true">
          <span key={selected}>{current.word}</span>
        </div>
        <div className="bw-stage-ground" aria-hidden="true" />
        <div className="bw-stage-product" data-domain={domain}>
          {domain === "interior" ? (
            <Suspense fallback={null}>
              <WelcomeRoom paused={paused} />
            </Suspense>
          ) : (
            <WelcomeVisual frameless showCaption={false} />
          )}
        </div>
        <div className="bw-stage-bust" aria-hidden="true">
          <span key={selected}>
            <PixelFace team={current} />
          </span>
        </div>
      </div>
      <div className="bw-stage-chips" role="group" aria-label="AI 팀 선택">
        {TEAMS.map((team) => (
          <button
            key={team.key}
            ref={(node) => {
              chips.current[team.key] = node;
            }}
            type="button"
            className={`bw-stage-chip bw-stage-team-${team.key}`}
            aria-label={`${team.name} 업무 소개`}
            aria-pressed={selected === team.key}
            onClick={() => select(team.key, originOf(team.key))}
          >
            <span className="bw-stage-face">
              <PixelFace team={team} />
            </span>
            <span className="bw-stage-chip-name">{team.name}</span>
          </button>
        ))}
      </div>
      <div className="bw-stage-foot">
        <p
          key={selected}
          className="bw-stage-description"
          aria-live={stage.touched ? "polite" : "off"}
        >
          <span className="bw-stage-description-number" aria-hidden="true">
            0{TEAMS.indexOf(current) + 1}
          </span>
          <span>{domain === "interior" ? INTERIOR_DETAILS[current.key] : current.detail}</span>
        </p>
        <button
          type="button"
          className="bw-stage-pause"
          aria-pressed={paused}
          onClick={() => {
            stage.setPaused(!paused);
            resetTilt();
          }}
        >
          <span aria-hidden="true">{paused ? "▷" : "Ⅱ"}</span>
          {paused ? "움직임 재생" : "움직임 멈춤"}
        </button>
      </div>
    </section>
  );
}
