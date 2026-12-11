/**
 * 스피커 소리 거르기. 방금 읽은 문장과 같은 글이 들리면 고객 말이 아니라 스피커 소리로 봅니다.
 *
 * 읽는 동안에는 받아쓰기를 쉬지만, 읽기가 끝난 직후(블루투스 스피커는 소리가 늦게 끝납니다)나
 * 끼어들기로 멈춘 직후에는 읽던 소리의 꼬리가 받아쓰기에 잡힐 수 있습니다. 잡히는 것은 대개 문장 끝 몇 음절입니다.
 * - 즉시 반응처럼 정해 둔 말(fixed)은 고객이 답할 보기가 없어서 조각만 들려도 스피커 소리로 봅니다.
 * - 답 문장은 고객이 질문의 보기("사무용", "16기가요")를 그대로 답할 수 있습니다. 그래서 문장 대부분이 들리거나,
 *   짧은 끝 조각이 낱말 중간에서 시작하거나 두 낱말에 걸칠 때만 스피커 소리로 봅니다.
 *   마지막 낱말 하나를 통째로 말한 것은 고객 말로 둡니다.
 * - 문장 첫머리부터 같은 말은 고객 말로 둡니다. 첫머리는 받아쓰기를 쉬는 동안 읽혀서 스피커 소리로 다시 잡힐 수
 *   없습니다. 확인 질문("RTX 5070 Ti 말씀이신가요?")에 모델 이름으로 답한 말이 여기에 듭니다.
 */
import { compactSpeech } from "./turnIntent";

export interface SpokenLine {
  /** 화면 글과 읽은 글(숫자를 한글로 바꾼 것). 받아쓰기는 둘 중 어느 꼴로도 나옵니다. */
  texts: readonly string[];
  /** 읽기를 끝냈거나 멈춘 시각(ms). */
  at: number;
  /** 즉시 반응, 취소·이어서 보기 답, 진행 안내, 인사 답처럼 정해 둔 말. */
  fixed?: boolean;
}

/** 읽기를 끝낸 뒤 이 안에 시작한 말만 견줘 봅니다. */
export const ECHO_WINDOW_MS = 3000;
/**
 * 받아쓰기는 읽기가 끝난 뒤에 다시 켜지므로 들은 말의 시작이 읽기를 끝낸 시각보다 앞설 수 없습니다.
 * 이보다 더 앞서면 그 전에 들린 다른 소리(기침, 앞 소리 꼬리)의 시각이라 견주지 않습니다.
 */
export const ECHO_EARLY_MS = 250;
/** 기억해 두는 최근 문장 수. */
export const ECHO_LINES = 4;
/** 답 문장은 끝 조각(이만큼까지)이 낱말 중간에서 시작하거나 두 낱말에 걸칠 때 스피커 소리로 봅니다. */
const TAIL_MAX = 6;
/** 답 문장의 이만큼 이상이 그대로 들리면 스피커 소리로 봅니다. */
const WHOLE_SHARE = 0.6;
/** 받아쓰기가 조금 틀린 긴 소리는 두 글자 묶음이 이만큼 겹치면 스피커 소리로 봅니다. */
const FUZZY_MIN = 8;
const FUZZY_OVERLAP = 0.85;

function bigrams(text: string): string[] {
  const out: string[] = [];
  for (let index = 0; index < text.length - 1; index += 1) out.push(text.slice(index, index + 2));
  return out;
}

function overlap(heard: string, line: string): number {
  const grams = bigrams(heard);
  if (!grams.length) return 0;
  const pool = new Map<string, number>();
  for (const gram of bigrams(line)) pool.set(gram, (pool.get(gram) ?? 0) + 1);
  let hit = 0;
  for (const gram of grams) {
    const left = pool.get(gram) ?? 0;
    if (left > 0) {
      hit += 1;
      pool.set(gram, left - 1);
    }
  }
  return hit / grams.length;
}

/** 문장의 마지막 낱말(띄어쓰기와 부호를 지운 꼴). */
function lastWord(text: string): string {
  const words = text
    .split(/[\s.,!?~…·'"“”‘’()[\]-]+/)
    .map(compactSpeech)
    .filter(Boolean);
  return words[words.length - 1] ?? "";
}

function echoOf(heard: string, text: string, fixed: boolean): boolean {
  const line = compactSpeech(text);
  if (heard.length < 2 || !line) return false;
  if (line.includes(heard)) {
    if (fixed) return true;
    if (line.startsWith(heard)) return false;
    if (heard.length >= 4 && heard.length >= line.length * WHOLE_SHARE) return true;
    if (heard.length > TAIL_MAX || !line.endsWith(heard)) return false;
    return heard !== lastWord(text);
  }
  // 조금 틀리게 받아쓰인 말도 첫머리가 같으면 고객 말로 둡니다("RTX 5070 Ti요").
  if (!fixed && heard.slice(0, 2) === line.slice(0, 2)) return false;
  return heard.length >= FUZZY_MIN && overlap(heard, line) >= FUZZY_OVERLAP;
}

/** heardAt 은 들은 말이 시작한 시각입니다. */
export function isEcho(
  heard: string,
  lines: readonly SpokenLine[],
  heardAt: number,
  windowMs = ECHO_WINDOW_MS,
): boolean {
  const compact = compactSpeech(heard);
  return lines.some(
    (line) =>
      heardAt >= line.at - ECHO_EARLY_MS &&
      heardAt - line.at <= windowMs &&
      line.texts.some((text) => echoOf(compact, text, line.fixed === true)),
  );
}

/** 최근 문장 목록에 한 줄을 더합니다(오래된 것부터 버림). */
export function rememberSpoken(
  lines: readonly SpokenLine[],
  line: SpokenLine,
  limit = ECHO_LINES,
): SpokenLine[] {
  return [...lines, line].slice(-limit);
}

// --- 끼어들기 B(?barge=b): 상담원이 읽는 동안에도 받아쓰기를 켜 둡니다. ---
// 그 받아쓰기에는 스피커 소리(지금 읽는 문장)가 먼저 잡히고, 고객이 끼어든 말은 그 뒤에 붙습니다.

/** 읽는 동안 들은 낱말이 읽는 글과 이만큼 겹치면(두 글자 묶음) 스피커 소리로 봅니다. 받아쓰기가 조금 틀린 경우입니다. */
const OVERHEARD_OVERLAP = 0.6;
/** compactSpeech 가 지우는 글자. */
const COMPACT_DROPPED = /[\s.,!?~…·'"“”‘’()[\]-]/;

/**
 * 엿듣는 동안 읽은 문장들, 읽은 차례대로. 문장마다 화면 글과 읽은 글(숫자를 한글로 바꾼 것)을 둡니다.
 * 받아쓰기는 둘 중 어느 꼴로도 나옵니다. 글 하나만 주면 그 글 하나로 된 문장입니다.
 */
export type ReadSentences = readonly (string | readonly string[])[];

function compactSentences(read: ReadSentences): string[][] {
  return read.map((sentence) =>
    (typeof sentence === "string" ? [sentence] : sentence).map(compactSpeech).filter(Boolean),
  );
}

function echoWord(word: string, forms: readonly string[]): boolean {
  return forms.some(
    (text) => text.includes(word) || (word.length >= 3 && overlap(word, text) >= OVERHEARD_OVERLAP),
  );
}

/** 두 낱말이 읽은 글에서 붙어 있습니다. 한 문장 안이거나, 앞 문장의 끝과 바로 다음 문장의 첫머리입니다. */
function adjacent(first: string, second: string, sentences: readonly string[][]): boolean {
  const both = first + second;
  if (sentences.some((forms) => forms.some((text) => text.includes(both)))) return true;
  return sentences.some(
    (forms, index) =>
      index + 1 < sentences.length &&
      forms.some((text) => text.endsWith(first)) &&
      sentences[index + 1].some((text) => text.startsWith(second)),
  );
}

/**
 * 읽는 동안 들은 글을 앞쪽 스피커 소리와 그 뒤 고객 말로 나눕니다. 앞에서부터 읽은 글에 든 낱말을 걷어 내고,
 * 처음으로 읽은 글에 없는 낱말부터를 고객 말로 봅니다. 고객이 읽은 글의 낱말로 말을 시작하면 그 낱말은 걷힐 수 있습니다.
 * 한 글자 낱말('네', '볼', '수')은 어디에나 있어서 따로 보지 않고, 앞이나 뒤 낱말과 붙은 꼴이 읽은 글에 있을 때만
 * 스피커 소리로 봅니다. 그래서 "네, 잠시만요."의 '네'는 걷고, 읽기 뒤에 고객이 답한 '네'는 남깁니다.
 */
export function splitOverheard(
  heard: string,
  read: ReadSentences,
): { echo: string; customer: string } {
  const words = heard
    .trim()
    .split(/\s+/)
    .filter((word) => compactSpeech(word));
  const compact = words.map(compactSpeech);
  const sentences = compactSentences(read);
  const forms = sentences.flat();
  let index = 0;
  while (index < words.length) {
    const word = compact[index];
    const echo =
      word.length >= 2
        ? echoWord(word, forms)
        : (index > 0 && adjacent(compact[index - 1], word, sentences)) ||
          (index + 1 < words.length && adjacent(word, compact[index + 1], sentences));
    if (!echo) break;
    index++;
  }
  return { echo: words.slice(0, index).join(" "), customer: words.slice(index).join(" ") };
}

/**
 * text 의 앞에서 compactSpeech 꼴로 prefix 만큼을 걷어 낸 나머지. text 가 prefix 보다 짧고 앞이 맞으면 빈 글,
 * 앞이 다르면 null 입니다.
 */
export function dropCompactPrefix(text: string, prefix: string): string | null {
  const want = [...prefix];
  if (!want.length) return text;
  const chars = [...text.normalize("NFC")];
  let matched = 0;
  for (let index = 0; index < chars.length; index++) {
    const char = chars[index];
    if (COMPACT_DROPPED.test(char)) continue;
    if (char.toLowerCase() !== want[matched]) return null;
    matched++;
    if (matched === want.length) {
      let rest = index + 1;
      while (rest < chars.length && COMPACT_DROPPED.test(chars[rest])) rest++;
      return chars.slice(rest).join("");
    }
  }
  return "";
}

/** 끼어들 때 정한 스피커 소리 앞부분. 넘겨받은 받아쓰기의 결과마다 이만큼을 걷어 냅니다. */
export interface OverheardEcho {
  /** 걷어 낼 앞부분(compactSpeech 꼴). */
  compact: string;
  /** 앞부분을 다시 잴 때와, 앞부분이 맞지 않을 때(받아쓰기가 앞을 고쳐 씀) 낱말 단위로 견줄 읽은 문장들. */
  lines: ReadSentences;
}

/**
 * 넘겨받은 뒤 결과마다 앞쪽 스피커 소리를 다시 잽니다. 받아쓰기는 소리보다 늦게 나와서, 멈추기 직전에 나간 소리가
 * 멈춘 뒤의 결과에 붙어 옵니다. 앞부분은 늘기만 합니다.
 */
export function growOverheard(
  echo: OverheardEcho,
  finalText: string,
  interimText: string,
): OverheardEcho {
  const heard = [finalText, interimText].filter(Boolean).join(" ");
  const fresh = compactSpeech(splitOverheard(heard, echo.lines).echo);
  return fresh.length > echo.compact.length ? { ...echo, compact: fresh } : echo;
}

/**
 * 넘겨받은 받아쓰기의 확정 글과 잠정 글에서 스피커 소리 앞부분을 걷어 냅니다. 받아쓰기 결과는 쌓이므로
 * 앞부분은 확정 글 앞에 있거나, 확정 글이 짧으면 나머지가 잠정 글 앞에 있습니다.
 */
export function trimOverheard(
  finalText: string,
  interimText: string,
  echo: OverheardEcho,
): { finalText: string; interimText: string } {
  const finalCompact = [...compactSpeech(finalText)];
  const want = [...echo.compact];
  const fallback = (text: string) => splitOverheard(text, echo.lines).customer;
  if (finalCompact.length >= want.length) {
    const rest = dropCompactPrefix(finalText, echo.compact);
    return { finalText: rest ?? fallback(finalText), interimText };
  }
  const head = dropCompactPrefix(finalText, want.slice(0, finalCompact.length).join(""));
  if (head === null) return { finalText: fallback(finalText), interimText: fallback(interimText) };
  const tail = dropCompactPrefix(interimText, want.slice(finalCompact.length).join(""));
  return { finalText: head, interimText: tail ?? fallback(interimText) };
}
