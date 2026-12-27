import { canOpen, STEP_LABELS, STEPS, type ConsultState, type Step } from "./state";

/**
 * 단계 단추 하나가 지금 어떤 상태인가.
 * done 은 이미 지난 단계라 눌러서 돌아가 고칠 수 있고, locked 는 앞 조건이 모자라 아직 못 간다.
 */
export type StepMode = "current" | "done" | "open" | "locked";

export function stepMode(state: ConsultState, step: Step): StepMode {
  if (step === state.step) return "current";
  if (!canOpen(state, step)) return "locked";
  return STEPS.indexOf(step) < STEPS.indexOf(state.step) ? "done" : "open";
}

/** 아직 못 가는 단계가 왜 막혔는지. 방 단계 아래 안내 문구와 같은 말을 쓴다 */
function lockedReason(state: ConsultState, step: Step): string {
  if (!state.measured) return "방의 가로와 세로를 적으면 열려요.";
  switch (step) {
    case "pick":
      return "살 가구를 하나 이상 정하면 열려요.";
    case "place":
      return "가구를 하나 이상 정하면 열려요.";
    case "quote":
      return "고른 가구가 하나 이상 있으면 열려요.";
    default:
      return "";
  }
}

/** 단추 위에 올리면 보이는 설명. 눌러도 되는지, 안 되면 왜인지 말한다 */
export function stepHint(state: ConsultState, step: Step): string {
  const label = STEP_LABELS[step];
  switch (stepMode(state, step)) {
    case "current":
      return `지금 보고 있는 ${label} 단계예요.`;
    case "done":
      return `${label} 단계로 돌아가 고칠 수 있어요. 고른 내용은 그대로 남아요.`;
    case "open":
      return `${label} 단계로 가기`;
    case "locked":
      return lockedReason(state, step);
  }
}

/** 지금 단계 앞에서 열 수 있는 가장 가까운 단계 */
export function previousStep(state: ConsultState): Step | null {
  const before = STEPS.slice(0, STEPS.indexOf(state.step)).reverse();
  return before.find((step) => canOpen(state, step)) ?? null;
}
