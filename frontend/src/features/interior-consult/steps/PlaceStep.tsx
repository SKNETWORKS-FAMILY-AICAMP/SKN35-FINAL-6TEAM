import { useScreenCommand, nextStep } from "../../chat/screenCommands";
import { useState, type Dispatch } from "react";
import {
  autoArrange,
  clampTo,
  footprint,
  gapsAround,
  pairedChair,
  passText,
  turned,
  type Verdict,
} from "../arrange";
import { RoleIcon } from "../RoleIcon";
import { canOpen, type ConsultAction, type ConsultState } from "../state";
import { cm, sizeText, ROLE_LABELS } from "../types";
import { CmField, StepHeading } from "./fields";

const SIDES = { north: "위", east: "오른쪽", south: "아래", west: "왼쪽" } as const;

export function PlaceStep({
  state,
  dispatch,
  verdict,
  selectedId,
  onSelect,
  onRoute,
}: {
  state: ConsultState;
  dispatch: Dispatch<ConsultAction>;
  verdict: Verdict;
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  onRoute: (id: string | null) => void;
}) {
  const [notice, setNotice] = useState("");
  const { room, items, rules } = state;
  const chair = pairedChair(items);
  const selected = items.find((item) => item.id === selectedId && item !== chair) ?? null;
  const rect = selected && footprint(selected);
  const move = (change: { x?: number; y?: number }) =>
    selected && dispatch({ type: "MOVE", item: clampTo(room, { ...selected, ...change }) });

  function arrange() {
    const found = autoArrange(room, items, rules, { nodes: 20000, checks: 160 });
    if (found) dispatch({ type: "AUTO", items: found });
    setNotice(
      found
        ? "걸리는 곳이 없는 자리를 찾아 놓았습니다."
        : "벽을 따라 놓아 봤지만 모두 들어가는 자리를 찾지 못했습니다. 가구를 바꾸거나 지나다닐 폭을 줄여 보세요.",
    );
  }

  useScreenCommand((text) => {
    const rotation =
      /^(침대|책상|의자|옷장|소파|테이블)(?:을|를)?\s*(?:90도\s*)?돌려\s*(?:줘|주세요)$/.exec(text);
    const slide =
      /^(침대|책상|의자|옷장|소파|테이블)(?:을|를)?\s*(왼쪽|오른쪽|위|아래)(?:으로|로)?\s*(\d{1,3})\s*(?:cm|센티(?:미터)?)\s*(?:옮겨|이동해)\s*(?:줘|주세요)$/.exec(
        text,
      );
    const target = rotation ?? slide;
    if (target) {
      const item = items.find((i) => ROLE_LABELS[i.role] === target[1]);
      if (!item || item === chair) return "방에서 개별로 움직일 수 있는 가구를 말씀해 주세요.";
      const delta = slide ? Number(slide[3]) * 10 : 0;
      const direction = slide?.[2];
      const moved = rotation
        ? turned(room, item)
        : clampTo(room, {
            ...item,
            x: item.x + (direction === "왼쪽" ? -delta : direction === "오른쪽" ? delta : 0),
            y: item.y + (direction === "위" ? -delta : direction === "아래" ? delta : 0),
          });
      dispatch({ type: "MOVE", item: moved });
      onSelect(item.id);
      return item.label + " 배치를 반영했습니다.";
    }
    if (/^자동\s*배치(?:해\s*(?:줘|주세요)|하기)?$/.test(text)) {
      arrange();
      return "배치 검사 결과를 확인해 주세요.";
    }
    if (
      (nextStep.test(text) ||
        /^(?:이대로\s*)?견적(?:을)?\s*(?:보기|보여\s*(?:줘|주세요))$/.test(text)) &&
      canOpen(state, "quote")
    ) {
      dispatch({ type: "GO", step: "quote" });
      return "선택한 가구의 견적을 표시합니다.";
    }
  });
  return (
    <div className="ic-step">
      <StepHeading title="배치 확인">
        방 그림에서 가구를 끌어 옮기세요.
        <span className="ic-hover-only">
          {" "}
          키보드로는 화살표 5cm, Shift와 함께 누르면 1cm, R은 90도 돌리기입니다.
        </span>
      </StepHeading>

      <section
        className="ic-verdict"
        data-blocked={verdict.blocked ? "" : undefined}
        aria-labelledby="ic-verdict"
      >
        <h2 id="ic-verdict" aria-live="polite">
          {verdict.blocked ? `걸리는 곳 ${verdict.issues.length}군데` : "걸리는 곳이 없습니다"}
        </h2>
        {verdict.blocked ? (
          <ul>
            {verdict.issues.map((issue) => {
              const target = items.find((item) => issue.ids.includes(item.id));
              return (
                <li key={issue.key}>
                  <button
                    type="button"
                    disabled={!target}
                    onClick={() => onSelect(target?.id ?? null)}
                  >
                    {issue.text}
                  </button>
                </li>
              );
            })}
          </ul>
        ) : (
          <p>{passText(verdict, rules)}</p>
        )}
        <div className="ic-auto">
          <button type="button" className="pc-button pc-secondary" onClick={arrange}>
            자동 배치
          </button>
          {state.beforeAuto && (
            <button
              type="button"
              className="pc-inline-button"
              onClick={() => {
                dispatch({ type: "UNDO_AUTO" });
                setNotice("이전 배치로 돌렸습니다.");
              }}
            >
              이전 배치로
            </button>
          )}
          <small>벽을 따라 자리를 찾는 규칙입니다. AI 추천이 아닙니다.</small>
        </div>
        {notice && (
          <p className="ic-hint" role="status">
            {notice}
          </p>
        )}
      </section>

      <section className="pc-section" aria-labelledby="ic-items">
        <h2 id="ic-items">가구 자리</h2>
        <ul className="ic-items">
          {items.map((item) => (
            <li key={item.id}>
              <button
                type="button"
                aria-pressed={item.id === selectedId}
                disabled={item === chair}
                onClick={() => onSelect(item.id === selectedId ? null : item.id)}
              >
                <RoleIcon role={item.role} />
                <strong>{item.label}</strong>
                <span>{item === chair ? "책상 앞에 함께 움직입니다" : sizeText(item)}</span>
              </button>
              {item === selected && rect && (
                <div className="ic-position">
                  <CmField
                    label="왼쪽 벽에서"
                    value={rect.x}
                    min={0}
                    max={Math.max(0, room.width - rect.width)}
                    onChange={(x) => move({ x })}
                  />
                  <CmField
                    label="위쪽 벽에서"
                    value={rect.y}
                    min={0}
                    max={Math.max(0, room.depth - rect.depth)}
                    onChange={(y) => move({ y })}
                  />
                  <button
                    type="button"
                    className="pc-button pc-secondary"
                    onClick={() => dispatch({ type: "MOVE", item: turned(room, item) })}
                  >
                    90도 돌리기
                  </button>
                  <dl>
                    {gapsAround(room, items, item).map((gap) => (
                      <div key={gap.side}>
                        <dt>
                          {SIDES[gap.side]} {gap.to}까지
                        </dt>
                        <dd>{gap.distance > 0 ? `${cm(gap.distance)}cm` : "붙음"}</dd>
                      </div>
                    ))}
                  </dl>
                </div>
              )}
            </li>
          ))}
        </ul>
      </section>

      {verdict.routes.length > 0 && (
        <section className="pc-section" aria-labelledby="ic-routes">
          <h2 id="ic-routes">문에서 걸어가는 길</h2>
          <ul className="ic-routes" onPointerLeave={() => onRoute(null)}>
            {verdict.routes.map((route) => {
              const label = items.find((item) => item.id === route.id)?.label ?? "가구";
              return (
                <li key={route.id}>
                  <button
                    type="button"
                    data-narrow={route.narrowest || !route.width ? "" : undefined}
                    onPointerEnter={() => onRoute(route.id)}
                    onFocus={() => onRoute(route.id)}
                    onBlur={() => onRoute(null)}
                  >
                    {label} 앞까지
                    <strong>
                      {!route.width
                        ? "막힘"
                        : route.narrowest
                          ? `가장 좁은 곳 ${cm(route.width)}cm`
                          : `${cm(route.width)}cm 이상`}
                    </strong>
                  </button>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      <div className="ic-actions">
        {verdict.blocked && <p>걸리는 곳은 견적에도 적어 둡니다.</p>}
        {canOpen(state, "quote") ? (
          <button
            type="button"
            className="pc-button pc-primary"
            onClick={() => dispatch({ type: "GO", step: "quote" })}
          >
            이대로 견적 보기
          </button>
        ) : (
          <button
            type="button"
            className="pc-button pc-primary"
            onClick={() => dispatch({ type: "GO", step: state.buy.length ? "pick" : "room" })}
          >
            {state.buy.length ? "살 가구 고르기" : "살 가구 정하기"}
          </button>
        )}
      </div>
    </div>
  );
}
