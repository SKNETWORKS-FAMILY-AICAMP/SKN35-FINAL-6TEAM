import { useId, useState, type Dispatch } from "react";
import { wallLength } from "../arrange";
import { freeStarts, nearestFree, OPENING_SPACING, openingClashes } from "../openings";
import { ROOM_MAX, ROOM_MIN } from "../parseNeeds";
import { RoleIcon } from "../RoleIcon";
import { canOpen, countOf, MAX_COUNT, type ConsultAction, type ConsultState } from "../state";
import {
  cm,
  FLOOR_FINISHES,
  ROLE_LABELS,
  ROLES,
  WALL_LABELS,
  WALLS,
  windowSpan,
  won,
  type Opening,
  type Role,
  type Size,
} from "../types";
import { CmField, Segments, StepHeading } from "./fields";

const WALL_OPTIONS = WALLS.map((wall) => ({ value: wall, label: WALL_LABELS[wall] }));
const OPENING_NAMES = { door: "문", window: "창" } as const;

/** 이 문·창과 겹치는 다른 문·창 */
const clashesWith = (room: ConsultState["room"], opening: Opening) =>
  openingClashes(room).flatMap(([a, b]) =>
    a.id === opening.id ? [b] : b.id === opening.id ? [a] : [],
  );
const PASSAGES = [500, 600, 700, 800, 900];

/** 이미 있는 가구를 켤 때 처음 채워 두는 크기. 고객이 자기 가구를 재서 바꾼다 */
const OWN_START: Record<Role, Size> = {
  bed: { width: 1000, depth: 2000, height: 450 },
  desk: { width: 1200, depth: 600, height: 730 },
  chair: { width: 500, depth: 500, height: 850 },
  wardrobe: { width: 800, depth: 600, height: 2000 },
  sofa: { width: 1800, depth: 900, height: 850 },
  table: { width: 1000, depth: 700, height: 730 },
};

function OpeningFields({
  opening,
  state,
  dispatch,
}: {
  opening: Opening;
  state: ConsultState;
  dispatch: Dispatch<ConsultAction>;
}) {
  const { room } = state;
  const long = wallLength(opening.wall, room);
  const door = opening.kind === "door";
  const change = (value: Partial<Opening>) =>
    dispatch({ type: "OPENING", id: opening.id, change: value });
  const fromLabel =
    opening.wall === "north" || opening.wall === "south" ? "왼쪽 끝에서" : "위쪽 끝에서";
  const others = clashesWith(room, opening);
  const ranges = freeStarts(room, opening).map(([a, b]) =>
    a === b ? `${cm(a)}cm` : `${cm(a)}~${cm(b)}cm`,
  );
  const spot = nearestFree(room, opening, OPENING_SPACING) ?? nearestFree(room, opening);
  const span = windowSpan(opening, room.height);
  return (
    <div className="ic-opening">
      <Segments
        label={door ? "문이 있는 벽" : "창이 있는 벽"}
        value={opening.wall}
        options={WALL_OPTIONS}
        onChange={(wall) => change({ wall })}
      />
      <div className="ic-fields">
        <CmField
          label={fromLabel}
          testId={`${opening.id}-offset`}
          value={opening.offset}
          min={0}
          max={Math.max(0, long - opening.width)}
          onChange={(offset) => change({ offset })}
        />
        <CmField
          label={door ? "문 폭" : "창 폭"}
          value={opening.width}
          min={300}
          max={Math.min(long, door ? 2000 : 6000)}
          onChange={(width) =>
            change({ width, clear: door && opening.clear ? width : opening.clear })
          }
        />
        {!door && (
          <>
            <CmField
              label="창 높이"
              testId="window-height"
              value={span.height}
              min={300}
              max={room.height}
              onChange={(height) => change({ height })}
            />
            <CmField
              label="바닥에서 창까지"
              testId="window-sill"
              value={span.sill}
              min={0}
              max={room.height - 300}
              onChange={(sill) => change({ sill })}
            />
          </>
        )}
      </div>
      {others.length > 0 && (
        <div className="ic-clash">
          <p className="pc-error">
            {others.map((other) => OPENING_NAMES[other.kind]).join(", ")}과 겹칩니다.{" "}
            {ranges.length
              ? `${fromLabel} ${ranges.join(" 또는 ")}로 적으면 겹치지 않습니다.`
              : "이 벽에는 겹치지 않게 둘 자리가 없습니다. 다른 벽을 고르거나 폭을 줄여 주세요."}
          </p>
          {spot !== null && (
            <button
              type="button"
              className="pc-inline-button"
              onClick={() => change({ offset: spot })}
            >
              가까운 빈 자리로 옮기기
            </button>
          )}
        </div>
      )}
      {door && (
        <Segments
          label="여는 방식"
          value={opening.clear ? "in" : "out"}
          options={[
            { value: "in", label: "방 안으로 열림" },
            { value: "out", label: "밖으로 열림, 미닫이" },
          ]}
          onChange={(value) => change({ clear: value === "in" ? opening.width : 0 })}
        />
      )}
    </div>
  );
}

/** 바닥 마감. 방 그림의 바닥 색만 바꾼다 */
function FloorField({
  state,
  dispatch,
}: {
  state: ConsultState;
  dispatch: Dispatch<ConsultAction>;
}) {
  const name = useId();
  const floor = state.room.floor ?? "oak";
  return (
    <fieldset className="ic-segments ic-floors">
      <legend>바닥</legend>
      <div>
        {FLOOR_FINISHES.map((option) => (
          <label key={option.value}>
            <input
              type="radio"
              name={name}
              checked={option.value === floor}
              onChange={() => dispatch({ type: "FLOOR", floor: option.value })}
            />
            <span>
              <i className="ic-swatch" data-floor={option.value} aria-hidden="true" />
              {option.label}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function BudgetField({
  state,
  dispatch,
}: {
  state: ConsultState;
  dispatch: Dispatch<ConsultAction>;
}) {
  const id = useId();
  const [draft, setDraft] = useState<string | null>(null);
  const shown = draft ?? (state.budget === null ? "" : state.budget.toLocaleString("ko-KR"));
  return (
    <div className="pc-field">
      <label htmlFor={id}>가구에 쓸 돈</label>
      <div className="pc-budget-input">
        <span aria-hidden="true">₩</span>
        <input
          id={id}
          className="ic-budget"
          type="text"
          inputMode="numeric"
          autoComplete="off"
          placeholder="정하지 않음"
          value={shown}
          onChange={(event) => {
            const digits = event.target.value.replace(/\D/g, "").slice(0, 9);
            setDraft(digits ? Number(digits).toLocaleString("ko-KR") : "");
            dispatch({ type: "BUDGET", budget: digits && Number(digits) ? Number(digits) : null });
          }}
          onBlur={() => setDraft(null)}
        />
      </div>
      <small className="ic-hint">
        배송비와 설치비는 따로입니다.
        {state.budget !== null &&
          state.budget < 10_000 &&
          ` 적어 주신 금액은 ${won(state.budget)}입니다.`}
      </small>
    </div>
  );
}

export function RoomStep({
  state,
  dispatch,
}: {
  state: ConsultState;
  dispatch: Dispatch<ConsultAction>;
}) {
  const { room, measured } = state;
  // 하나만 적었을 때 다른 쪽을 예시 값으로 채우면 고객이 잰 값처럼 보인다.
  const [typed, setTyped] = useState<{ width: number | null; depth: number | null }>(() => ({
    width: measured ? room.width : null,
    depth: measured ? room.depth : null,
  }));
  const [seen, setSeen] = useState(room);
  if (seen !== room) {
    setSeen(room);
    if (measured) setTyped({ width: room.width, depth: room.depth });
  }
  const resize = (next: typeof typed) => {
    setTyped(next);
    dispatch({
      type: "ROOM",
      size: {
        ...(next.width ? { width: next.width } : {}),
        ...(next.depth ? { depth: next.depth } : {}),
      },
      measured: Boolean(next.width && next.depth),
    });
  };
  const [windowOpen, setWindowOpen] = useState(true);
  const door = room.openings.find((opening) => opening.id === "door");
  const window = room.openings.find((opening) => opening.id === "window");
  const windowSize = window && windowSpan(window, room.height);
  const clash = openingClashes(room)[0];
  // 집에 있는 가구만 넣었으면 고를 것이 없어 바로 배치로 간다.
  const next = state.buy.length || !state.items.length ? "pick" : "place";
  const ready = canOpen(state, next) && !clash;
  const reason = !measured
    ? "방의 가로와 세로를 적어 주세요."
    : clash
      ? "문과 창이 겹칩니다. 자리를 바꿔 주세요."
      : !state.buy.length && !state.items.length
        ? "살 가구를 하나 이상 골라 주세요."
        : null;

  return (
    <div className="ic-step">
      <StepHeading title="방 크기부터 알려 주세요">
        적으신 크기로 방을 그립니다. 벽에서 벽까지 안쪽을 재 주세요.
      </StepHeading>

      <section className="pc-section" aria-labelledby="ic-size">
        <h2 id="ic-size">방 크기</h2>
        <div className="ic-fields">
          <CmField
            label="가로"
            testId="room-width"
            value={typed.width}
            min={ROOM_MIN}
            max={ROOM_MAX}
            placeholder={cm(room.width)}
            onChange={(width) => resize({ ...typed, width })}
          />
          <CmField
            label="세로"
            testId="room-depth"
            value={typed.depth}
            min={ROOM_MIN}
            max={ROOM_MAX}
            placeholder={cm(room.depth)}
            onChange={(depth) => resize({ ...typed, depth })}
          />
          <CmField
            label="천장 높이"
            value={room.height}
            min={1800}
            max={4000}
            onChange={(height) => dispatch({ type: "ROOM", size: { height }, measured })}
          />
        </div>
        <p className="pc-fineprint">
          네모난 방만 그릴 수 있습니다. 기둥이나 튀어나온 벽이 있으면 안쪽 네모 크기로 적어 주세요.
        </p>
        <FloorField state={state} dispatch={dispatch} />
      </section>

      <section className="pc-section" aria-labelledby="ic-openings">
        <h2 id="ic-openings">문과 창</h2>
        <details className="ic-details">
          <summary>
            <strong>문</strong>
            {door
              ? `${WALL_LABELS[door.wall]}, 폭 ${cm(door.width)}cm, ${door.clear ? "방 안으로 열림" : "밖으로 열림"}`
              : "없음"}
          </summary>
          {door && <OpeningFields opening={door} state={state} dispatch={dispatch} />}
        </details>
        <details
          className="ic-details"
          open={windowOpen}
          onToggle={(event) => setWindowOpen(event.currentTarget.open)}
        >
          <summary>
            <strong>창</strong>
            {window && windowSize
              ? `${WALL_LABELS[window.wall]}, 폭 ${cm(window.width)}cm, 높이 ${cm(windowSize.height)}cm`
              : "없음"}
          </summary>
          {window && <OpeningFields opening={window} state={state} dispatch={dispatch} />}
          <label className="ic-check">
            <input
              type="checkbox"
              checked={Boolean(window)}
              onChange={(event) =>
                dispatch({
                  type: "OPENING",
                  id: "window",
                  change: event.target.checked ? {} : null,
                })
              }
            />
            창이 있어요
          </label>
        </details>
        <p className="pc-fineprint">방 그림에서 문이나 창 이름표를 끌면 벽을 따라 옮겨집니다.</p>
        {clash && (
          <p className="pc-error" role="alert">
            {OPENING_NAMES[clash[0].kind]}과 {OPENING_NAMES[clash[1].kind]}이{" "}
            {WALL_LABELS[clash[0].wall]}에서 겹칩니다. 위에서 문이나 창을 펼쳐 자리를 바꿔 주세요.
          </p>
        )}
      </section>

      <section className="pc-section" aria-labelledby="ic-roles">
        <h2 id="ic-roles">가구</h2>
        <ul className="ic-roles">
          {ROLES.map((role) => {
            const buying = state.buy.includes(role);
            const own = state.own[role];
            return (
              <li key={role} data-on={buying || own ? "" : undefined}>
                <RoleIcon role={role} />
                <strong>{ROLE_LABELS[role]}</strong>
                <div className="ic-role-buttons">
                  <button
                    type="button"
                    aria-pressed={buying}
                    onClick={() => dispatch({ type: "BUY", role, on: !buying })}
                  >
                    살 거예요
                  </button>
                  <button
                    type="button"
                    aria-pressed={Boolean(own)}
                    onClick={() =>
                      dispatch({ type: "OWN", role, size: own ? null : OWN_START[role] })
                    }
                  >
                    집에 있어요
                  </button>
                </div>
                {(buying || own) && (
                  <Stepper
                    label={`${ROLE_LABELS[role]} 개수`}
                    testId={`count-${role}`}
                    value={countOf(state, role)}
                    max={MAX_COUNT}
                    onChange={(count) => dispatch({ type: "COUNT", role, count })}
                  />
                )}
                {own && (
                  <div className="ic-own">
                    {(
                      [
                        ["width", "너비"],
                        ["depth", "깊이"],
                        ["height", "높이"],
                      ] as const
                    ).map(([key, label]) => (
                      <CmField
                        key={key}
                        label={label}
                        value={own[key] ?? null}
                        min={200}
                        max={4000}
                        onChange={(value) =>
                          dispatch({ type: "OWN", role, size: { ...own, [key]: value } })
                        }
                      />
                    ))}
                    <p className="ic-hint">
                      {own.width && own.depth && own.height
                        ? "집에서 잰 크기와 다르면 고쳐 주세요. 직접 버튼을 눌렀을 때의 처음 값은 예시입니다."
                        : "너비·깊이·높이를 입력하면 이 가구도 방에 표시됩니다."}
                    </p>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      </section>

      <section className="pc-section" aria-labelledby="ic-limits">
        <h2 id="ic-limits">예산과 지나다닐 폭</h2>
        <BudgetField state={state} dispatch={dispatch} />
        <Segments
          label="지나다닐 폭"
          value={state.rules.passage}
          options={[...new Set([...PASSAGES, state.rules.passage])]
            .sort((a, b) => a - b)
            .map((value) => ({ value, label: `${cm(value)}cm` }))}
          onChange={(passage) => dispatch({ type: "RULES", change: { passage } })}
        />
        <p className="ic-hint">
          60cm는 처음 값이고 정해진 기준이 아닙니다. 짐을 들고 다니거나 휠체어가 지나가면 넓혀
          주세요.
        </p>
      </section>

      <div className="ic-actions">
        {reason && <p id="ic-room-reason">{reason}</p>}
        <button
          type="button"
          className="pc-button pc-primary"
          disabled={!ready}
          aria-describedby={reason ? "ic-room-reason" : undefined}
          onClick={() => dispatch({ type: "GO", step: next })}
        >
          {next === "pick" ? "가구 고르기" : "배치 보기"}
        </button>
      </div>
    </div>
  );
}

/** 같은 가구를 몇 개 놓는가. 1부터 max 까지 */
function Stepper({
  label,
  value,
  max,
  testId,
  onChange,
}: {
  label: string;
  testId: string;
  value: number;
  max: number;
  onChange: (value: number) => void;
}) {
  return (
    <div className="ic-count" role="group" aria-label={label}>
      <span>개수</span>
      <button
        type="button"
        aria-label={`${label} 줄이기`}
        disabled={value <= 1}
        onClick={() => onChange(value - 1)}
      >
        −
      </button>
      <output aria-live="polite" data-testid={testId}>
        {value}
      </output>
      <button
        type="button"
        aria-label={`${label} 늘리기`}
        disabled={value >= max}
        onClick={() => onChange(value + 1)}
      >
        +
      </button>
    </div>
  );
}
