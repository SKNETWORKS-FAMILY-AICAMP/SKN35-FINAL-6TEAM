/**
 * 말로 한 견적 승인과 결제는 바로 실행하지 않고 한 번 더 묻습니다.
 * 받아쓰기가 잘못 들은 말이나 덜 끝난 받아쓰기만으로 구매가 실행되지 않게, 분명한 '네'가 와야 실행합니다.
 * 글 입력과 선택지는 묻지 않습니다(ChatPanel 이 말로 한 턴에만 씁니다).
 *
 * 읽는 문장에는 '네' 같은 답 낱말을 넣지 않습니다. 스피커 소리 거르기는 답 문장의 첫머리와 마지막 낱말을
 * 고객 말로 두므로(echoGuard), 질문에 답 낱말이 있으면 되돌아온 스피커 소리가 답으로 잡힐 수 있습니다.
 */
import { approval, commandText, payment } from "./screenCommands";

export type SpokenConfirmKind = "approval" | "payment";

/** 답을 기다리는 확인 하나. */
export interface SpokenConfirm {
  /** 실행할 명령 글(commandText 로 다듬은 꼴). */
  command: string;
  kind: SpokenConfirmKind;
  /** 물을 때의 화면. 답할 때 화면이 바뀌었으면 실행하지 않습니다. */
  scope: object | null;
  askedAt: number;
}

/** 물은 뒤 이 시간이 지나 온 '네'로는 실행하지 않습니다. */
export const SPOKEN_CONFIRM_TTL_MS = 30_000;

/**
 * 아직 답을 기다리는 확인이 있는지(물은 뒤 SPOKEN_CONFIRM_TTL_MS 안).
 * 음성 엔진은 이때 '잠깐만요', '그만'을 바로 처리하지 않고 답으로 보내며, 말 끝을 일찍 자르지 않습니다.
 */
export function awaitingSpokenConfirm(pending: SpokenConfirm | null, now: number): boolean {
  return pending !== null && now - pending.askedAt <= SPOKEN_CONFIRM_TTL_MS;
}

type Verb = "승인" | "저장" | "확정" | "결제";
const VERBS: Verb[] = ["승인", "저장", "확정", "결제"];

/** 말로 한 승인이나 결제 명령인지. 화면이 쓰는 정규식을 그대로 씁니다. */
export function spokenConfirmKind(text: string): SpokenConfirmKind | null {
  const said = commandText(text);
  if (payment.test(said)) return "payment";
  if (approval.test(said)) return "approval";
  return null;
}

function verbOf(kind: SpokenConfirmKind, command: string): Verb {
  if (kind === "payment") return "결제";
  if (command.includes("저장")) return "저장";
  if (command.includes("확정")) return "확정";
  return "승인";
}

function question(verb: Verb): string {
  return verb === "결제" ? "정말 이 견적으로 결제할까요?" : `정말 이 견적을 ${verb}할까요?`;
}

function cancelText(verb: Verb): string {
  return `${verb}하지 않았어요. ${verb}하려면 다시 말씀해 주세요.`;
}

function expiredText(verb: Verb): string {
  return `확인 시간이 지나 ${verb}하지 않았어요. ${verb}하려면 다시 말씀해 주세요.`;
}

function changedText(verb: Verb): string {
  return `화면이 바뀌어 ${verb}하지 않았어요. 지금 견적을 확인하고 다시 말씀해 주세요.`;
}

export function confirmQuestion(kind: SpokenConfirmKind, command: string): string {
  return question(verbOf(kind, command));
}

/** 이 확인에서 읽을 수 있는 문장 전부. 스피커 소리 거르기에서 정해 둔 말로 씁니다. */
export const SPOKEN_CONFIRM_TEXTS: readonly string[] = VERBS.flatMap((verb) => [
  question(verb),
  cancelText(verb),
  expiredText(verb),
  changedText(verb),
]);

/** 부정이나 망설임이 하나라도 있으면 실행하지 않습니다("네 아니요", "괜찮아요"도 실행하지 않음). */
const NEGATION =
  /아니|아뇨|말고|말아|하지\s*마|안\s*(?:할|해|돼|되)|취소|잠깐|잠시만|그만|멈춰|조용히|싫|나중에|다음에|아직|됐어|괜찮|필요\s*없/;
/**
 * 받아쓰기는 '네'를 '내', '녜'로 적기도 합니다. '알겠어요'는 넣지 않습니다. 즉시 반응 "네, 알겠어요."가
 * 스피커로 되돌아와 승낙으로 잡히면 안 되기 때문입니다.
 */
const YES_WORD = String.raw`(?:네|넵|넹|예|내|녜|응|그래요?|맞아요?|맞습니다|좋아요?|좋습니다|오케이|ok|okay)`;
const FILLER = String.raw`(?:그럼|그냥|바로)`;
/** 동작 이름. "결제 진행"처럼 이어 말해도 됩니다. */
const ACTION: Record<SpokenConfirmKind, string> = {
  payment: String.raw`(?:결제(?:\s*진행)?|진행)`,
  approval: String.raw`(?:(?:승인|저장|확정)(?:\s*진행)?|진행)`,
};
/** 하라는 말끝: 해, 해 주세요, 해줘요, 해요, 할게요, 하기, 부탁해요 */
const DO = String.raw`(?:해(?:\s*(?:줘요?|주세요))?|해요|할게요?|합니다|하자|하기|부탁(?:해요|합니다|드려요|드립니다))`;
const YES: Record<SpokenConfirmKind, RegExp> = {
  payment: yesPattern("payment"),
  approval: yesPattern("approval"),
};

/**
 * 승낙 말 전체: "네", "네 결제", "네, 결제해 주세요", "어 결제해", "그렇게 해 줘요",
 * "결제해 주세요 네". '어', '음'은 동작이 뒤따를 때만 승낙으로 봅니다.
 */
function yesPattern(kind: SpokenConfirmKind): RegExp {
  const act = String.raw`(?:(?:${ACTION[kind]}\s*)?${DO}|그렇게\s*${DO})`;
  const words = String.raw`${YES_WORD}(?:[\s,]*${YES_WORD})*`;
  const afterYes = String.raw`(?:${act}|${ACTION[kind]})`;
  return new RegExp(
    String.raw`^(?:${words}(?:[\s,]+(?:${FILLER}\s*)?${afterYes})?|(?:(?:어|음)[\s,]+)?(?:${FILLER}\s*)?${act})(?:[\s,]+${words})?$`,
  );
}

export type ConfirmAnswer = "yes" | "no" | "other";

/**
 * 확인 질문 뒤에 들은 말을 가립니다.
 * yes: 말 전체가 분명한 승낙이거나 같은 종류의 명령을 다시 한 것. no: 부정이나 망설임이 든 말.
 * other: 그 밖의 말(새 요청). 물음표가 든 말은 승낙으로 보지 않습니다.
 */
export function readConfirmAnswer(text: string, kind: SpokenConfirmKind): ConfirmAnswer {
  if (/[?？]/.test(text)) return "other";
  const said = commandText(text).replace(/[\s,~]+$/, "");
  if (!said) return "other";
  if (NEGATION.test(said)) return "no";
  if (YES[kind].test(said) || spokenConfirmKind(said) === kind) return "yes";
  return "other";
}

export type SettledConfirm =
  /** 기다리던 확인이 없거나, 이 말은 확인의 답이 아닙니다(평소처럼 처리). */
  | { type: "none" }
  /** 분명한 승낙입니다. 물을 때 받은 명령을 실행합니다. */
  | { type: "run"; command: string }
  /** 실행하지 않습니다. 이 글로 답합니다. */
  | { type: "reply"; text: string };

/** 다음 입력 하나로 기다리던 확인을 풉니다. 이 결과와 상관없이 확인은 한 번만 씁니다. */
export function settleSpokenConfirm(
  pending: SpokenConfirm | null,
  input: { text: string; chip: boolean; now: number; scope: object | null },
): SettledConfirm {
  if (!pending || input.chip) return { type: "none" };
  const answer = readConfirmAnswer(input.text, pending.kind);
  if (answer === "other") return { type: "none" };
  const verb = verbOf(pending.kind, pending.command);
  if (answer === "no") return { type: "reply", text: cancelText(verb) };
  if (input.now - pending.askedAt > SPOKEN_CONFIRM_TTL_MS)
    return { type: "reply", text: expiredText(verb) };
  if (input.scope !== pending.scope) return { type: "reply", text: changedText(verb) };
  return { type: "run", command: pending.command };
}
