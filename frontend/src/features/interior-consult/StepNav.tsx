import type { Dispatch } from "react";
import { STEP_LABELS, STEPS, type ConsultAction, type ConsultState } from "./state";
import { previousStep, stepHint, stepMode } from "./stepModes";

export function StepNav({
  state,
  dispatch,
}: {
  state: ConsultState;
  dispatch: Dispatch<ConsultAction>;
}) {
  const modes = STEPS.map((step) => stepMode(state, step));
  return (
    <nav className="ic-journey" aria-label="상담 단계">
      <ol>
        {STEPS.map((item, index) => (
          <li key={item}>
            <button
              type="button"
              aria-current={item === state.step ? "step" : undefined}
              data-state={modes[index]}
              title={stepHint(state, item)}
              disabled={modes[index] === "locked"}
              onClick={() => dispatch({ type: "GO", step: item })}
            >
              <span>{index + 1}</span>
              {STEP_LABELS[item]}
            </button>
          </li>
        ))}
      </ol>
      {modes.includes("done") && (
        <p className="ic-journey-note">
          지난 단계를 누르면 돌아가서 고칠 수 있어요. 처음부터 다시 하지 않아도 되고, 고른 내용은
          그대로 남아요.
        </p>
      )}
    </nav>
  );
}

/** 단계 화면 아래 단추 줄에 두는 이전 단계 단추. 앞 단계가 없으면 그리지 않는다 */
export function BackStepButton({
  state,
  dispatch,
}: {
  state: ConsultState;
  dispatch: Dispatch<ConsultAction>;
}) {
  const target = previousStep(state);
  if (!target) return null;
  return (
    <button
      type="button"
      className="pc-button pc-secondary ic-back"
      aria-label="이전 단계"
      title={`${STEP_LABELS[target]} 단계로 돌아가요. 고른 내용은 그대로 남아요.`}
      onClick={() => dispatch({ type: "GO", step: target })}
    >
      <span aria-hidden="true">←</span>
      <span className="ic-back-text" aria-hidden="true">
        이전 단계
      </span>
    </button>
  );
}
