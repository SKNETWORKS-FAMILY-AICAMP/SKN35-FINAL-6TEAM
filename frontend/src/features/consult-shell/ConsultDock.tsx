import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import "./consultDock.css";

/** 넓으면 세 번째 칸, 중간 폭이면 오른쪽에서 덮고, 휴대폰은 아래 판. inline 은 설문처럼 제자리 */
export type DockMode = "column" | "overlay" | "sheet" | "inline";
const SIZES = ["peek", "half", "full"] as const;
type SheetSize = (typeof SIZES)[number];

const QUERIES = ["(max-width: 759px)", "(min-width: 1280px)"];

function widthMode(): DockMode {
  if (typeof window.matchMedia !== "function") return "column";
  if (window.matchMedia(QUERIES[0]).matches) return "sheet";
  return window.matchMedia(QUERIES[1]).matches ? "column" : "overlay";
}

function watchWidth(onChange: () => void) {
  if (typeof window.matchMedia !== "function") return () => {};
  const lists = QUERIES.map((query) => window.matchMedia(query));
  lists.forEach((list) => list.addEventListener?.("change", onChange));
  return () => lists.forEach((list) => list.removeEventListener?.("change", onChange));
}

/**
 * 상담 대화 칸. 안의 대화창은 접어도 그대로 붙어 있어 음성 연결과 대화 위치가 남는다.
 * 어느 모양이든 같은 자리에 그리고 속성만 바꾼다.
 */
export function ConsultDock({
  children,
  messageCount,
  inline = false,
}: {
  children: ReactNode;
  /** 접혀 있는 동안 온 새 말을 세는 데 쓴다 */
  messageCount: number;
  /** 대화 칸이 본문일 때. 접지 않고 제자리에 둔다 */
  inline?: boolean;
}) {
  const width = useSyncExternalStore(watchWidth, widthMode);
  const mode = inline ? "inline" : width;
  const [choice, setChoice] = useState<boolean | null>(null);
  const [size, setSize] = useState<SheetSize>("peek");
  const [seen, setSeen] = useState(messageCount);
  const [micOn, setMicOn] = useState(false);
  const dock = useRef<HTMLElement>(null);
  const drag = useRef<number | null>(null);
  const foldable = mode === "column" || mode === "overlay";
  const open = foldable ? (choice ?? mode === "column") : true;
  const unread = open ? 0 : Math.max(0, messageCount - seen);
  const toggle = () => setSize((now) => (now === "peek" ? "half" : "peek"));
  const resize = (by: number) =>
    setSize((now) => SIZES[Math.min(SIZES.length - 1, Math.max(0, SIZES.indexOf(now) + by))]);

  // 마이크는 대화창 안의 단추로만 켠다. 접은 뒤에도 켜져 있으면 알려야 해서 단추 상태를 읽는다.
  useEffect(() => {
    const node = dock.current;
    if (!node) return;
    const observer = new MutationObserver(() => {
      // 답을 읽는 동안에는 단추가 '그만 읽기'로 바뀌니 마지막 상태를 둔다.
      const button = node.querySelector('[data-testid="voice-mic"]');
      if (!button) return;
      const on = button.getAttribute("aria-pressed") === "true";
      setMicOn(on);
      if (on) setSize((now) => (now === "peek" ? "half" : now));
    });
    observer.observe(node, {
      subtree: true,
      childList: true,
      attributes: true,
      attributeFilter: ["aria-pressed"],
    });
    return () => observer.disconnect();
  }, []);

  // 아래 판의 높이만큼 본문 끝과 합계 띠를 올린다.
  useEffect(() => {
    const node = dock.current;
    if (!node || mode !== "sheet" || typeof ResizeObserver === "undefined") return;
    const root = document.documentElement;
    const observer = new ResizeObserver(() =>
      root.style.setProperty("--consult-sheet-h", `${node.offsetHeight}px`),
    );
    observer.observe(node);
    return () => {
      observer.disconnect();
      root.style.removeProperty("--consult-sheet-h");
    };
  }, [mode]);

  return (
    <>
      <aside
        ref={dock}
        className="consult-dock"
        aria-label="상담 대화"
        data-mode={mode}
        data-open={open}
        data-size={mode === "sheet" ? size : undefined}
        inert={!open}
        onSubmitCapture={() => setSize((now) => (now === "peek" ? "half" : now))}
      >
        {mode === "sheet" && (
          <button
            type="button"
            className="consult-dock-grip"
            aria-expanded={size !== "peek"}
            onPointerDown={(event) => {
              drag.current = event.clientY;
              event.currentTarget.setPointerCapture?.(event.pointerId);
            }}
            onPointerUp={(event) => {
              if (drag.current === null) return;
              const moved = drag.current - event.clientY;
              drag.current = null;
              if (Math.abs(moved) > 30) resize(moved > 0 ? 1 : -1);
              else toggle();
            }}
            onPointerCancel={() => {
              drag.current = null;
            }}
            // 글쇠로 누른 것만 여기서 받는다. 손가락과 마우스는 위에서 처리했다.
            onClick={(event) => {
              if (event.detail === 0) toggle();
            }}
          >
            <span>상담</span>
            <small>{size === "peek" ? "펼치기" : "접기"}</small>
          </button>
        )}
        {foldable && (
          <button
            type="button"
            className="consult-dock-close"
            aria-label="상담 닫기"
            onClick={() => {
              setSeen(messageCount);
              setChoice(false);
            }}
          >
            ×
          </button>
        )}
        <div className="consult-dock-body">{children}</div>
      </aside>
      {!open && (
        <button type="button" className="consult-launcher" onClick={() => setChoice(true)}>
          <span>상담 열기</span>
          {unread > 0 && <b aria-label={`새 말 ${unread}개`}>{unread}</b>}
          {micOn && <small>마이크 켜짐</small>}
        </button>
      )}
    </>
  );
}
