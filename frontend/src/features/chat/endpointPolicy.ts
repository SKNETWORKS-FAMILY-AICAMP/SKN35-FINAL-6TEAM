/**
 * 말 끝 판정: 받아쓴 글을 보고 침묵을 얼마나 더 기다릴지 정합니다.
 * 규칙 기반 첫 판이고, 학습한 턴 종료 분류기가 나중에 같은 모양(EndpointPolicy)으로 들어옵니다.
 * 판단은 마지막 어절 하나로 합니다. 문장 중간의 "요"(제가요, 노트북을요)는 앞 어절이라 영향이 없습니다.
 */

/**
 * push 는 누르고 말하기(서버 받아쓰기)로, 말 끝을 사람이 버튼으로 정한 턴입니다.
 * answer 는 상담원이 물은 뒤의 짧은 답(네, 아니요, 두 번째요)으로, B4(endpointDelayB)만 씁니다.
 */
export type EndpointRule =
  "final" | "continuation" | "filler" | "short" | "default" | "push" | "answer";

/** B4 가 받아쓰기를 일찍 멈춰(recognition.stop) 정한 판정의 사정. 시간 기록에만 씁니다. */
export interface FlushInfo {
  /** voice 는 소리 크기로 잡은 목소리 끝, stall 은 소리는 이어지는데 받아쓴 글이 멈춘 경우(주변 소리 상한). */
  trigger: "voice" | "stall";
  /** 받아쓰기를 멈춘 시각(ms). */
  at: number;
  /** 브라우저가 확정하지 않아 잠정 글을 그대로 받은 경우. */
  interim: boolean;
}

export interface EndpointDecision {
  delayMs: number;
  rule: EndpointRule;
  flush?: FlushInfo;
}

/** 판정에 쓰는 앞뒤 사정. 기본 정책(endpointDelay)은 쓰지 않습니다. */
export interface EndpointContext {
  /** 평소 듣기 중인지. B4 는 답을 기다리며 듣는 말에는 기본 규칙을 그대로 씁니다. */
  listening?: boolean;
  /** 상담원이 방금 한 말이 질문으로 끝났는지. */
  askedQuestion?: boolean;
}

export type EndpointPolicy = (text: string, context?: EndpointContext) => EndpointDecision;

/** 끝맺은 말. Chrome 확정 결과가 늦게 오는 만큼 짧게 잡지 않고 550ms 에서 시작합니다. */
export const FINAL_DELAY_MS = 550;
/** 질문에 대한 짧은 답(B4). */
export const ANSWER_DELAY_MS = 300;
/** 말이 이어질 조짐(조사·연결어미·채움말). */
export const CONTINUATION_DELAY_MS = 1400;
/** 판단이 안 서는 말과 짧은 말. */
export const DEFAULT_DELAY_MS = 800;
/** 이보다 짧은 말은 규칙을 믿지 않고 기본값을 씁니다. */
const MIN_SYLLABLES = 6;

/** 어절 전체가 이것일 때만 채움말로 봅니다("그래픽카드"의 "그"는 아님). */
const FILLERS = new Set([
  "음",
  "음음",
  "으음",
  "어",
  "어어",
  "그",
  "저",
  "아",
  "에",
  "그러니까",
  "그니까",
  "뭐랄까",
  "근데",
  "그리고",
  "그래서",
  "그러면",
  "그럼",
  "아니면",
  "혹시",
]);

/** 끝맺음 어미. 길게 맞는 것부터 봅니다. */
const FINAL_SUFFIXES = ["니다", "세요", "까요", "나요", "죠", "요", "다", "줘", "냐", "네"];
/** 끝맺음처럼 보이지만 명사인 어절. 끝맺음으로 치지 않습니다. */
const NOUNS_ENDING_LIKE_FINAL = new Set(["필요", "중요", "주요", "수요", "개요", "판다", "혼다"]);
/** 앞 음절 받침이 ㄹ 일 때만 끝맺음인 것: 할게 · 볼래 · 될까 · 좋을걸. "미래", "니까"는 아님. */
const RIEUL_FINALS = ["게", "래", "까", "걸"];
/** 그대로 끝맺음인 권유형. "개발자", "사용자"는 아님. */
const SUGGESTIONS = new Set(["하자", "보자", "가자", "사자", "그러자"]);
/** 띄어 쓴 보조 용언 한 글자로 끝나는 말: "맞춰 줘", "이걸로 해", "괜찮아 돼". */
const STANDALONE_FINALS = new Set(["줘", "해", "돼", "봐"]);

/** 말이 이어질 조짐. 어절이 이것보다 길 때만 봅니다(어절 하나짜리 "이", "가"는 아님). */
const CONTINUATION_SUFFIXES = [
  "에서",
  "으로",
  "이랑",
  "하고",
  "는데",
  "은데",
  "지만",
  "니까",
  "거나",
  "든지",
  "려고",
  "도록",
  "은",
  "는",
  "이",
  "가",
  "을",
  "를",
  "에",
  "로",
  "랑",
  "와",
  "과",
  "도",
  "만",
  "의",
  "고",
  "면",
];

const HANGUL_START = 0xac00;
const HANGUL_END = 0xd7a3;
const RIEUL_JONG = 8;

/** 한글 음절의 받침 번호. 한글이 아니면 null, 받침이 없으면 0. */
function finalConsonant(syllable: string | undefined): number | null {
  if (!syllable) return null;
  const code = syllable.charCodeAt(0);
  if (code < HANGUL_START || code > HANGUL_END) return null;
  return (code - HANGUL_START) % 28;
}

function hasRieulFinal(syllable: string | undefined): boolean {
  return finalConsonant(syllable) === RIEUL_JONG;
}

function syllableCount(text: string): number {
  let count = 0;
  for (const char of text) if (/[\p{L}\p{N}]/u.test(char)) count++;
  return count;
}

/** 끝 구두점·물결·말줄임을 걷어 냅니다. Chrome 한국어 결과에는 물음표가 거의 붙지 않습니다. */
function trimTail(text: string): string {
  return text.replace(/[\s.,!?~…·"'”’)\]]+$/u, "");
}

function isFinal(word: string): boolean {
  if (STANDALONE_FINALS.has(word)) return true;
  if (NOUNS_ENDING_LIKE_FINAL.has(word) || SUGGESTIONS.has(word)) return SUGGESTIONS.has(word);
  if (FINAL_SUFFIXES.some((suffix) => word.length > suffix.length && word.endsWith(suffix)))
    return true;
  const chars = [...word];
  const last = chars.at(-1);
  return (
    chars.length >= 2 && RIEUL_FINALS.includes(last ?? "") && hasRieulFinal(chars.at(-2) ?? "")
  );
}

function isContinuation(word: string): boolean {
  if (CONTINUATION_SUFFIXES.some((suffix) => word.length > suffix.length && word.endsWith(suffix)))
    return true;
  // 연결어미 "-서"(해서, 걸려서, 와서)는 앞 음절에 받침이 없습니다. "견적서", "순서"는 받침이 있어 빠집니다.
  const chars = [...word];
  return chars.length >= 2 && chars.at(-1) === "서" && finalConsonant(chars.at(-2)) === 0;
}

export const endpointDelay: EndpointPolicy = (text) => {
  const trimmed = trimTail(text.trim());
  const words = trimmed.split(/\s+/u).filter(Boolean);
  const last = words.at(-1) ?? "";
  if (last && FILLERS.has(last)) return { delayMs: CONTINUATION_DELAY_MS, rule: "filler" };
  if (syllableCount(trimmed) < MIN_SYLLABLES) return { delayMs: DEFAULT_DELAY_MS, rule: "short" };
  if (isFinal(last)) return { delayMs: FINAL_DELAY_MS, rule: "final" };
  if (isContinuation(last)) return { delayMs: CONTINUATION_DELAY_MS, rule: "continuation" };
  return { delayMs: DEFAULT_DELAY_MS, rule: "default" };
};

/** 질문 뒤에 혼자 와도 답이 끝난 것으로 볼 말. "아니", "그래"는 말을 이어 가는 첫머리로도 써서 넣지 않습니다. */
const YES_NO = new Set([
  "네",
  "예",
  "응",
  "넵",
  "그래요",
  "좋아",
  "좋아요",
  "좋습니다",
  "맞아",
  "맞아요",
  "맞습니다",
  "맞죠",
  "그럼요",
  "오케이",
  "아니요",
  "아니오",
  "아뇨",
  "아니에요",
  "아닙니다",
  "싫어요",
  "괜찮아요",
  "됐어요",
]);
/** 보기를 고르는 답: 두 번째요, 1번이요, 마지막 거요, 둘 다요. 띄어쓰기를 지운 글에 맞춥니다. */
const CHOICE =
  /^(?:(?:첫|두|세|네|다섯|여섯|일곱|여덟|아홉|열)번째|[0-9]+번|(?:일|이|삼|사|오|육|칠|팔|구|십)번|첫째|둘째|셋째|넷째|마지막|앞에|뒤에|둘다|전부|하나|둘|셋|넷)(?:거|것|걸|걸로|거로|으로|로)?(?:요|이요|예요|이에요)?$/u;

/** 예·아니요나 보기 고르기로 끝나는 짧은 답인지. "네 맞아요", "네, 두 번째요"처럼 둘을 붙인 답도 봅니다. */
export function isShortAnswer(text: string): boolean {
  const words = trimTail(text.trim())
    .split(/[\s,.!?~…]+/u)
    .filter(Boolean);
  if (!words.length || words.length > 4) return false;
  if (words.every((word) => YES_NO.has(word))) return true;
  const rest = YES_NO.has(words[0]) && words.length > 1 ? words.slice(1) : words;
  return CHOICE.test(rest.join(""));
}

/**
 * 묻는 말로 끝나는 어미. 마지막 어절 끝에서만 봅니다. 상담 답과 확인 질문은 묻는 말에 물음표를 달아서
 * 이 목록은 물음표가 빠졌을 때만 쓰입니다. 단정문이나 부탁에도 흔한 어미("올라가요", "차이가 나요",
 * "확인해 주세요", "참고하세요")는 넣지 않습니다.
 */
const QUESTION_ENDINGS = ["까요", "을까", "니까", "이세요"];
/** 답을 청하는 부탁의 앞말: "골라 주세요", "말씀해 주세요". "확인해 주세요"는 답을 청하지 않습니다. */
const ASKING_VERBS = new Set(["골라", "말씀해", "알려", "선택해", "정해", "말해"]);
/** 받침 번호(finalConsonant)의 ㄴ. */
const NIEUN_FINAL = 4;

function lastWords(text: string): string[] {
  return trimTail(text.trim()).split(/\s+/u).filter(Boolean);
}

/** "-ㄴ가요"(쓰실 건가요, 있으신가요). 앞 음절 받침이 ㄴ 일 때만 묻는 말로 봅니다("올라가요"는 아님). */
function endsWithNGayo(word: string): boolean {
  const chars = [...word];
  return chars.length >= 3 && word.endsWith("가요") && finalConsonant(chars.at(-3)) === NIEUN_FINAL;
}

/** "골라 주세요", "말씀해주세요"처럼 답을 청하는 부탁인지. */
function asksForAnswer(words: readonly string[]): boolean {
  const match = /^(.*)(?:주세요|주시겠어요|주실래요)$/u.exec(words.at(-1) ?? "");
  if (!match) return false;
  return ASKING_VERBS.has(match[1] || (words.at(-2) ?? ""));
}

/** 상담원이 방금 읽은 말이 질문으로 끝났는지(마지막 문장). */
export function asksQuestion(sentences: readonly string[]): boolean {
  const last = [...sentences].reverse().find((sentence) => sentence.trim());
  if (!last) return false;
  if (/[?？]["'”’)\]\s]*$/u.test(last)) return true;
  const words = lastWords(last);
  const word = words.at(-1) ?? "";
  if (asksForAnswer(words) || endsWithNGayo(word)) return true;
  return QUESTION_ENDINGS.some((ending) => word.length > ending.length && word.endsWith(ending));
}

/** B4 만: 이어 말할 조짐인 접속 부사. 기본 규칙의 채움말 목록에 있는 것("그리고", "근데")은 뺍니다. */
const B_CONJUNCTIONS = new Set([
  "그런데",
  "하지만",
  "그렇지만",
  "그러나",
  "그래도",
  "또는",
  "혹은",
  "게다가",
  "그러고",
  "그다음",
  "그다음에",
]);

/** B4 만: 접속 부사나 "-데"(쓸 건데, 포함인데)로 끝나면 뒤에 말이 더 온다고 봅니다. "-데요"는 끝맺음입니다. */
function trailsOff(word: string): boolean {
  return B_CONJUNCTIONS.has(word) || ([...word].length >= 2 && word.endsWith("데"));
}

/**
 * 말 끝 판정 B4 의 규칙(?eot=b). 평소 듣기에서만 기본 규칙과 다르고, 답을 기다리며 듣는 말은 기본 규칙 그대로입니다.
 * - 상담원이 물은 뒤의 짧은 답은 바로 받습니다.
 * - 짧은 말이라도 조사나 연결어미로 끝나면("노트북을") 이어질 말로 봅니다. 기본 규칙은 짧은 말의 어미를 믿지 않지만,
 *   일찍 확정하는 B 에서는 기다리는 쪽이 안전합니다.
 * - 접속 부사("그런데", "하지만")나 "-데"("쓸 건데")로 끝나도 이어질 말로 봅니다.
 * 소리 크기로 받아쓰기를 일찍 확정하는 쪽은 endpointFlush.ts 에 있습니다.
 */
export const endpointDelayB: EndpointPolicy = (text, context) => {
  if (!context?.listening) return endpointDelay(text);
  if (context.askedQuestion && isShortAnswer(text))
    return { delayMs: ANSWER_DELAY_MS, rule: "answer" };
  const decision = endpointDelay(text);
  if (decision.rule === "continuation" || decision.rule === "filler") return decision;
  const last = lastWords(text).at(-1) ?? "";
  const trails = trailsOff(last) || (decision.rule === "short" && isContinuation(last));
  return trails ? { delayMs: CONTINUATION_DELAY_MS, rule: "continuation" } : decision;
};

/** 시험과 예전 동작용 고정 대기. */
export function fixedEndpoint(delayMs: number): EndpointPolicy {
  return () => ({ delayMs, rule: "default" });
}
