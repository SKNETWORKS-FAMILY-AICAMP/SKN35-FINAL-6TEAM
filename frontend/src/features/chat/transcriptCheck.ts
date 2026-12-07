/**
 * 받아쓴 글 확인. 상담 서버가 상품 이름을 표준 표기로 바꾸고 매장 카탈로그에 잇습니다.
 * 카탈로그에 없는 번호면 보내지 말고 물어볼 질문과 후보를 돌려줍니다.
 * 늦거나 실패하면 받아쓴 글을 그대로 보냅니다. 확인 때문에 상담이 멈추지 않습니다.
 */

export interface CheckOption {
  label: string;
  /** 이 후보를 고르면 보낼 글 전체. */
  text: string;
}

export interface CheckConfirm {
  heard: string;
  question: string;
  options: CheckOption[];
}

export interface CheckMention {
  heard: string;
  status: "linked" | "variants" | "confirm" | "unknown";
  kind: string | null;
  product: string | null;
  candidates: string[];
}

export interface CheckOutcome {
  text: string;
  confirm: CheckConfirm | null;
  mentions: CheckMention[];
  normalized: string;
  llm: string;
  catalog: string;
  serverMs: number | null;
  failed: boolean;
}

export type TranscriptChecker = (text: string) => Promise<CheckOutcome>;

/** 서버 교정(2.2초)에 오가는 시간을 더한 값. 넘으면 받아쓴 글을 그대로 보냅니다. */
export const CHECK_TIMEOUT_MS = 2800;

function unchanged(text: string): CheckOutcome {
  return {
    text,
    confirm: null,
    mentions: [],
    normalized: text,
    llm: "off",
    catalog: "unknown",
    serverMs: null,
    failed: true,
  };
}

export function createTranscriptChecker(options: {
  endpoint: string;
  timeoutMs?: number;
  fetch?: typeof fetch;
}): TranscriptChecker {
  const request = options.fetch ?? ((...args: Parameters<typeof fetch>) => fetch(...args));
  const timeoutMs = options.timeoutMs ?? CHECK_TIMEOUT_MS;
  return async (text) => {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const response = await request(options.endpoint, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ text }),
        signal: controller.signal,
      });
      if (!response.ok) return unchanged(text);
      const body = (await response.json()) as {
        text?: unknown;
        confirm?: CheckConfirm | null;
        mentions?: CheckMention[];
        trace?: {
          normalized?: string;
          llm?: string;
          catalog?: string;
          timings_ms?: { total?: number };
        };
      };
      if (typeof body.text !== "string" || !body.text.trim()) return unchanged(text);
      return {
        text: body.text,
        confirm: body.confirm ?? null,
        mentions: Array.isArray(body.mentions) ? body.mentions : [],
        normalized: body.trace?.normalized ?? body.text,
        llm: body.trace?.llm ?? "off",
        catalog: body.trace?.catalog ?? "unknown",
        serverMs: body.trace?.timings_ms?.total ?? null,
        failed: false,
      };
    } catch {
      return unchanged(text);
    } finally {
      clearTimeout(timeout);
    }
  };
}

/** 확인을 기다리는 질문. base 는 '직접 고치기'로 입력칸에 채울 글입니다. */
export interface PendingConfirm extends CheckConfirm {
  base: string;
  /** 같은 질문을 몇 번 다시 했는지. 두 번째부터 글 입력을 권합니다. */
  retries: number;
}

const ORDINALS: [RegExp, number][] = [
  [/(첫\s?번째|첫\s?번|1\s?번|일\s?번|앞에\s?(거|것))/, 0],
  [/(두\s?번째|2\s?번|둘째)/, 1],
  [/(세\s?번째|3\s?번|셋째)/, 2],
  [/(마지막|맨\s?뒤|뒤에\s?(거|것))/, -1],
];
const YES = /^(네|예|응|맞아|맞습니다|그거|그걸로|좋아요)/;
const NO = /^(아니|아뇨|그거\s?말고)/;
const NO_WORD = /^(아니(요|오)?|아뇨|그거\s?말고)[\s,.!?~]*/;
/** 어느 후보인지 알 수 없는 맞장구나 머뭇거림만으로 된 말(예: "네", "네 맞아요", "음", "잠깐만요"). */
const VAGUE =
  /^((네|예|응|맞아요?|맞습니다|그거요?|그걸로요?|해\s?주세요|할게요|좋아요|음+|어+|잠깐만요?|잠시만요?|글쎄요?)[\s,.!?~]*)+$/;
/** 이만큼 길고 상품을 말하지 않았으면 확인 질문의 답이 아니라 새 요청으로 봅니다. */
const NEW_REQUEST_CHARS = 10;

function compact(value: string): string {
  return value.replace(/[\s-]/g, "").toUpperCase();
}

/** 후보 이름에서 숫자가 처음 나오는 곳부터 끝까지(예: "RTX 5070 Ti" 는 "5070 Ti"). 번호만 말한 답을 맞춥니다. */
function core(label: string): string {
  const tokens = label.split(/\s+/);
  const start = tokens.findIndex((token) => /\d/.test(token));
  return start < 0 ? "" : tokens.slice(start).join(" ");
}

function pickOption(said: string, options: CheckOption[]): CheckOption | null {
  const heard = compact(said);
  const byKey = (key: (option: CheckOption) => string) =>
    options
      .filter((option) => key(option) && heard.includes(compact(key(option))))
      .sort((a, b) => compact(key(b)).length - compact(key(a)).length)[0] ?? null;
  const named = byKey((option) => option.label) ?? byKey((option) => core(option.label));
  if (named) return named;
  for (const [pattern, index] of ORDINALS) {
    if (pattern.test(said)) {
      const option = index < 0 ? options[options.length - 1] : options[index];
      if (option) return option;
    }
  }
  return null;
}

export type ConfirmReply =
  | { kind: "option"; option: CheckOption }
  /** 아니라고만 했습니다. */
  | { kind: "no" }
  /** 어느 후보인지 알 수 없는 말입니다(후보가 여럿일 때의 "네", "음", "잠깐만요"). */
  | { kind: "vague" }
  | null;

/** 확인 질문에 말로 답한 것을 후보에 맞춥니다. 숫자·이름이 안 맞으면 null(서버 확인으로 넘김). */
export function pickConfirmReply(reply: string, pending: CheckConfirm): ConfirmReply {
  const said = reply.trim();
  const options = pending.options;
  // "5080 말고 5070이요"는 '말고' 뒤만, "아니요, 두 번째요"는 '아니요' 뒤만 봅니다.
  const negative = NO.test(said) || said.includes("말고");
  const rest = said.includes("말고")
    ? said.slice(said.lastIndexOf("말고") + 2)
    : said.replace(NO_WORD, "");
  const option = pickOption(rest, options);
  if (option) return { kind: "option", option };
  if (negative) return /[0-9A-Za-z가-힣]{2,}/.test(rest) ? null : { kind: "no" };
  if (options.length === 1 && YES.test(said)) return { kind: "option", option: options[0] };
  if (VAGUE.test(said)) return { kind: "vague" };
  return null;
}

/** 확인 질문 뒤에 한 말이 그 질문의 답이 아니라 새 요청으로 보이는지. 상품을 말하지 않은 긴 말입니다. */
export function looksLikeNewRequest(reply: string, outcome: CheckOutcome): boolean {
  if (NO.test(reply.trim()) || reply.includes("말고")) return false;
  if (outcome.mentions.length || outcome.confirm) return false;
  return compact(reply.replace(/[.,!?~]/g, "")).length >= NEW_REQUEST_CHARS;
}

/** 확인 답을 서버가 확인한 결과로 풉니다. 상품 하나로 연결되면 질문했던 글에 그 상품을 넣습니다. */
export function resolveWithOutcome(pending: PendingConfirm, outcome: CheckOutcome): string | null {
  const products = outcome.mentions
    .filter((mention) => mention.status === "linked" && mention.product)
    .map((mention) => mention.product as string);
  if (products.length !== 1) return null;
  const product = products[0];
  const option = pending.options.find((item) => compact(item.label) === compact(product));
  if (option) return option.text;
  if (pending.options.length) {
    const first = pending.options[0];
    return first.text.replace(first.label, product);
  }
  return pending.base.includes(pending.heard) ? pending.base.replace(pending.heard, product) : null;
}
