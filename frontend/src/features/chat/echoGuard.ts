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
