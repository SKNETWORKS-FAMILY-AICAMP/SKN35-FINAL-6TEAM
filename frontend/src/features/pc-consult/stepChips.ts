/**
 * 부품 단계 칩 하나가 지금 어떤 상태인가.
 * done 은 이미 고른 부품이라 눌러서 돌아가 다시 고를 수 있고, busy 는 고른 부품이지만 지금은 못 누르며,
 * locked 는 앞 부품을 고르기 전이라 아직 못 간다.
 */
export type ChipMode = "current" | "done" | "open" | "busy" | "locked";

/** 칩이 놓인 화면. 못 누를 때 왜인지 말하는 문구가 화면마다 다르다 */
export type ChipScreen = "selection" | "quote" | "other";

export function chipMode({
  here,
  disabled,
  selected,
}: {
  here: boolean;
  disabled: boolean;
  selected: boolean;
}): ChipMode {
  if (here) return "current";
  if (!disabled) return selected ? "done" : "open";
  return selected ? "busy" : "locked";
}

/** 칩 위에 올리면 보이는 설명. 눌러도 되는지, 안 되면 왜인지 말한다 */
export function chipHint(
  mode: ChipMode,
  label: string,
  { screen, stale }: { screen: ChipScreen; stale: boolean },
): string {
  switch (mode) {
    case "current":
      return `지금 고르는 ${label} 단계예요.`;
    case "done":
      return stale
        ? `앞 부품이 바뀌어 ${label} 다시 확인이 필요해요. 눌러서 확인해요.`
        : `${label} 단계로 돌아가 다시 고를 수 있어요.`;
    case "open":
      return `${label} 단계로 가기`;
    case "busy":
    case "locked":
      if (screen === "quote") return "이 부품은 견적 표의 '변경 요청'으로 바꿔요.";
      if (screen === "other") return "지금 화면에서는 누를 수 없어요.";
      return mode === "busy"
        ? "지금은 다른 작업 중이라 누를 수 없어요."
        : "앞 부품을 먼저 고르면 열려요.";
  }
}
