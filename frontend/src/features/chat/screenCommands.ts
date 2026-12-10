import { createContext, useContext, useLayoutEffect, useMemo, useRef, useState } from "react";

export type ScreenCommand = (text: string) => string | Promise<string> | undefined;

export function useConsultControls(sessionId: string) {
  const active = useRef<{
    run: ScreenCommand;
    scope: object;
    applyRecommendation?: () => string;
  } | null>(null);
  const [inputHost, setInputHost] = useState<HTMLDivElement | null>(null);
  return { sessionId, active, inputHost, setInputHost };
}

export const ConsultControls = createContext<ReturnType<typeof useConsultControls> | null>(null);

/** Only the component that owns the current selection/confirmation can execute it. */
export function useScreenCommand(
  handle: ScreenCommand,
  enabled = true,
  selectionKey = "",
  applyRecommendation?: () => string,
) {
  const active = useContext(ConsultControls)?.active;
  const scope = useMemo(() => ({ selectionKey }), [selectionKey]);
  useLayoutEffect(() => {
    if (!active || !enabled) return;
    const handler = { run: handle, scope, applyRecommendation };
    active.current = handler;
    return () => {
      if (active.current === handler) active.current = null;
    };
  }, [active, enabled, handle, scope, applyRecommendation]);
}

export function commandText(text: string) {
  return text
    .normalize("NFKC")
    .trim()
    .replace(/[.!。]+$/, "")
    .trim()
    .toLowerCase();
}

// A question, negation or quoted instruction must never approve a financial action.
export const approval =
  /^(?:(?:(?:이|현재)\s*(?:구성|견적)(?:으로|을|서)?\s*)?(?:견적(?:서)?(?:을)?\s*)?(?:승인|확정|저장)|(?:이|현재)\s*구성으로\s*확인)(?:할게요?|해(?:\s*(?:줘|주세요))?|합니다|하자|하기)?$/;
export const payment =
  /^(?:(?:이|현재)\s*(?:구성|금액|견적)(?:으로|을)?\s*)?(?:동의하고\s*)?(?:모의\s*)?결제(?:할게요?|해(?:\s*(?:줘|주세요))?|합니다|하자|하기)$/;
export const consent =
  /^(?:(?:주의사항|조건|호환성\s*조건)(?:을|에)?\s*(?:확인하고|확인했으니)?\s*)?동의(?:할게요?|합니다|해요)(?:\s*[,，]?\s*승인할게요?)?$/;
const recommendation =
  /^(?:(?:네가|니가|너가|ai가?)\s*)?추천(?:해\s*(?:준|주는|주신|주시는)|한|하는|하신|된|되는)?\s*/;
const wholeChoice = /(?:(?:전체|모든)\s*)?(?:구성|조합|견적|걸|거|것)\s*(?:으?로|대로)\s*/;
const itemChoice = /(?:후보|부품|제품|상품|모델|걸|것|거)?(?:으?로)?$/;
const recommendedItem = new RegExp(recommendation.source + itemChoice.source);
const unspecifiedItem = new RegExp(recommendation.source + /(?:걸|것|거)?(?:으?로)?$/.source);
const pickAction =
  /(?:고르자|고를(?:게|래)요?|골라(?:\s*(?:줘요?|주세요))?|(?:선택|진행)(?:하자|할(?:게|래)요?|해(?:\s*(?:줘요?|주세요))?))/;
export const acceptRecommendation = new RegExp(
  recommendation.source +
    wholeChoice.source +
    `(?:가자|하자|할게요?|갈게요?|${pickAction.source})$`,
);
const chooseEnding = new RegExp(
  String.raw`(?:으?로\s*(?:하자|할게요?|해(?:\s*(?:줘|주세요))?)|(?:을|를)?\s*(?:${pickAction.source}|선택|담아\s*(?:줘|주세요))|(?:으?로)?\s*갈게요?)$`,
);
/** 부품 선택을 맡기는 발화는 추천에만 쓰고 저장·결제 동의와 분리한다. */
export function delegatesBuild(text: string) {
  return /^(?:뭐\s*없어[.,]?\s*)?(?:(?:나머지(?:는|도)?|그것도|부품(?:은|을)?)\s*)?(?:다\s*)?(?:(?:네가|너가|니가|ai가)\s*)?알아서\s*(?:맞춰(?:서)?|골라(?:서)?|추천)?\s*해\s*(?:줘|주세요)(?:[.,]?\s*나\s*(?:이런\s*거\s*)?잘\s*몰라(?:요)?)?$/.test(
    text,
  );
}

export const nextStep =
  /^(?:다음(?:\s*단계)?(?:으로)?|계속|상담\s*시작|설계\s*시작|추천\s*시작)(?:\s*(?:해\s*(?:줘|주세요)|할게요?|진행해\s*줘|가자|넘어가|보여\s*줘))?$/;

export function chooseShown<T>(
  text: string,
  items: T[],
  name: (item: T) => string,
  choose: (item: T) => string,
  label: string,
  recommended?: (item: T) => boolean,
  forwardUnmatched = false,
): string | undefined {
  const input = commandText(text);
  if (acceptRecommendation.test(input)) return;
  if (/[?？]|말고|말아|하지\s*마|취소|만약|말라고|않|비교|어떤|어때/.test(input)) return;
  const ordinal =
    /^(?:([1-9]\d*)\s*(?:번(?:째)?|번째)|((?:첫|두|세|네|다섯|여섯|일곱|여덟|아홉|열))\s*번째)/;
  const match = chooseEnding.exec(input);
  const target = (match ? input.slice(0, match.index) : input).trim();
  const number = ordinal.exec(target);
  let matches: T[];
  if (number) {
    const qualifier = target.slice(number[0].length).trim();
    if (
      qualifier &&
      ![
        label.toLowerCase(),
        "요",
        "후보",
        "제품",
        "부품",
        "상품",
        "걸",
        "거",
        "것",
        "가구",
      ].includes(qualifier)
    )
      return match ? "표시된 목록에서 하나의 후보를 지정해 주세요." : undefined;
    const index = number[1]
      ? Number(number[1]) - 1
      : ["첫", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉", "열"].indexOf(number[2]);
    matches = items.slice(index, index + 1);
  } else if (/^(?:이걸|이거|이것|이 제품|이 부품)$/.test(target)) {
    if (!match) return;
    matches = items;
  } else if (recommendedItem.test(target.replace(label.toLowerCase(), "").trim())) {
    if (!match) return;
    // Let the consultation resolve whether an unqualified recommendation means the whole build.
    if (forwardUnmatched && unspecifiedItem.test(target)) return;
    matches = recommended ? items.filter(recommended) : [];
  } else {
    const key = target.replace(/\s/g, "");
    if (!match && key.length < 2) return;
    matches = key
      ? items.filter((item) => name(item).toLowerCase().replace(/\s/g, "").includes(key))
      : [];
    if (!matches.length && (!match || forwardUnmatched)) return;
  }
  if (matches.length !== 1)
    return matches.length > 1
      ? "일치하는 후보가 여러 개예요. 화면의 번호나 제품명을 말씀해 주세요."
      : "현재 화면에서 고를 후보의 번호나 제품명을 말씀해 주세요.";
  return choose(matches[0]);
}
