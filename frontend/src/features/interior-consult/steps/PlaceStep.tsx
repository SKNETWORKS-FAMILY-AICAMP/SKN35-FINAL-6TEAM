import { useScreenCommand, nextStep } from "../../chat/screenCommands";
import { useId, useState, type Dispatch } from "react";
import {
  autoArrange,
  clampTo,
  footprint,
  gapsAround,
  seatedSet,
  passText,
  turnedTo,
  turnOf,
  type Verdict,
} from "../arrange";
import { isQuarter, normalAngle } from "../geometry";
import { RoleIcon } from "../RoleIcon";
import { ProductPhoto } from "./PickStep";
import { canOpen, type ConsultAction, type ConsultState } from "../state";
import { BackStepButton } from "../StepNav";
import { cm, sizeText, ROLE_LABELS, type Role, type Turn } from "../types";
import { CmField, Segments, StepHeading } from "./fields";

const SIDES = { north: "위", east: "오른쪽", south: "아래", west: "왼쪽" } as const;

/** 방향을 묻는 말. 침대는 머리(뒤), 나머지는 앞이 보는 쪽으로 묻는다 */
const FACING: Record<Role, { label: string; back: boolean }> = {
  bed: { label: "머리를 두는 쪽", back: true },
  desk: { label: "앉는 쪽", back: false },
  chair: { label: "앉는 쪽", back: false },
  wardrobe: { label: "문을 여는 쪽", back: false },
  sofa: { label: "앉는 쪽", back: false },
  table: { label: "앞이 보는 쪽", back: false },
};
/** 돌린 횟수마다 앞이 보는 쪽. 0 이면 등이 위쪽 벽을 보고 앞이 아래를 향한다 */
const FRONT: Record<Turn, string> = { 0: "아래", 1: "왼쪽", 2: "위", 3: "오른쪽" };
const ORDER = ["위", "오른쪽", "아래", "왼쪽"];

function facingOptions(role: Role) {
  const turns: Turn[] = [0, 1, 2, 3];
  return turns
    .map((turn) => ({
      value: turn as number,
      label: FRONT[(FACING[role].back ? (turn + 2) % 4 : turn) as Turn],
    }))
    .sort((a, b) => ORDER.indexOf(a.label) - ORDER.indexOf(b.label));
}

/** 0~359도. 막대로 끌거나 숫자로 적는다 */
function AngleField({ value, onChange }: { value: number; onChange: (angle: number) => void }) {
  const id = useId();
  const [typed, setTyped] = useState<string | null>(null);
  const [seen, setSeen] = useState(value);
  // 손잡이나 단추로 돌리면 적던 값을 버리고 실제 각도를 보인다.
  if (seen !== value) {
    setSeen(value);
    if (typed !== null && normalAngle(Number(typed)) !== value) setTyped(null);
  }
  const shown = typed ?? String(value);
  const number = Number(shown);
  const problem = shown.trim() && !Number.isInteger(number) ? "정수로 적어 주세요." : null;
  return (
    <div className="pc-field ic-field ic-angle">
      <label htmlFor={id}>각도</label>
      <div className="ic-angle-row">
        <input
          type="range"
          min={0}
          max={359}
          step={1}
          value={value}
          aria-label="각도 막대"
          data-testid="angle-range"
          onChange={(event) => onChange(Number(event.target.value))}
        />
        <span className="ic-unit">
          <input
            id={id}
            type="text"
            inputMode="numeric"
            autoComplete="off"
            data-testid="angle-input"
            value={shown}
            aria-invalid={problem !== null}
            aria-describedby={`${id}-note`}
            onChange={(event) => {
              const next = event.target.value;
              setTyped(next);
              const angle = Number(next);
              if (next.trim() && Number.isInteger(angle)) onChange(normalAngle(angle));
            }}
            onBlur={() => setTyped(null)}
          />
          <i aria-hidden="true">도</i>
        </span>
      </div>
      <small id={`${id}-note`} className={problem ? "pc-error" : "ic-hint"}>
        {problem ?? "위에서 볼 때 시계 방향입니다. 0도면 앞이 아래쪽을 봅니다."}
      </small>
    </div>
  );
}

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
  const sitting = seatedSet(items);
  const selected = items.find((item) => item.id === selectedId && !sitting.has(item)) ?? null;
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
      // 같은 종류가 여럿이면 고른 것을, 아니면 첫 번째를 움직인다. 책상 짝 의자는 책상을 따라간다.
      const named = items.filter((i) => ROLE_LABELS[i.role] === target[1] && !sitting.has(i));
      const item = named.find((i) => i.id === selectedId) ?? named[0];
      if (!item) return "방에서 개별로 움직일 수 있는 가구를 말씀해 주세요.";
      const delta = slide ? Number(slide[3]) * 10 : 0;
      const direction = slide?.[2];
      const moved = rotation
        ? turnedTo(room, item, item.angle + 90)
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
        방 그림에서 가구를 끌어 옮기세요. 가구 앞의 각도 손잡이를 잡고 끌면 아무 각도로나
        돌아갑니다.
        <span className="ic-hover-only">
          {" "}
          키보드로는 화살표 5cm, Shift와 함께 누르면 1cm 옮깁니다. R은 시계 방향으로 15도, Shift+R은
          반대로 15도 돌립니다.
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
                disabled={sitting.has(item)}
                onClick={() => onSelect(item.id)}
              >
                {(() => {
                  const product = state.picks[item.role];
                  return product && product.sku === item.sku ? (
                    <span className="ic-thumb">
                      <ProductPhoto product={product} compact />
                    </span>
                  ) : (
                    <RoleIcon role={item.role} />
                  );
                })()}
                <strong>{item.label}</strong>
                <span>{sitting.has(item) ? "책상 앞에 함께 움직입니다" : sizeText(item)}</span>
              </button>
              {item === selected && rect && (
                <div className="ic-position">
                  <CmField
                    label="왼쪽 벽에서"
                    value={rect.x}
                    min={0}
                    max={Math.max(0, Math.floor(room.width - rect.width))}
                    onChange={(x) => move({ x })}
                  />
                  <CmField
                    label="위쪽 벽에서"
                    value={rect.y}
                    min={0}
                    max={Math.max(0, Math.floor(room.depth - rect.depth))}
                    onChange={(y) => move({ y })}
                  />
                  <Segments
                    label={`방향: ${FACING[item.role].label}`}
                    value={isQuarter(item.angle) ? turnOf(item.angle) : -1}
                    options={facingOptions(item.role)}
                    onChange={(turn) =>
                      dispatch({ type: "MOVE", item: turnedTo(room, item, turn * 90) })
                    }
                  />
                  <AngleField
                    value={item.angle}
                    onChange={(angle) =>
                      dispatch({ type: "MOVE", item: turnedTo(room, item, angle) })
                    }
                  />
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
        <BackStepButton state={state} dispatch={dispatch} />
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
