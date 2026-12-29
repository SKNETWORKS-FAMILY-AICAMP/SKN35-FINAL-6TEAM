/**
 * 말하기용 다듬기. 상담 답은 화면에 읽히도록 쓴 글이라 목록 기호, 근거 표시, 괄호 예시, 빗금이 많습니다.
 * 음성으로는 앞부분만 짧게 읽고 나머지는 화면에 둡니다. 화면 글은 바꾸지 않습니다.
 *
 * 도메인과 상관없는 규칙만 둡니다. 상품 이름·단위 읽기는 speechText.ts(toSpoken)가 맡습니다.
 * 숫자, 모델명, 가격은 바꾸지 않습니다. 빼는 것은 [..] 표시와 "(예: ..)" 괄호, 내부 표시 줄뿐입니다.
 */
import { endsSentence } from "./sentenceSplitter";
import { PARTICLE_PATTERN, fitParticle } from "./speechText";

/**
 * 읽을 글의 대략적인 상한(다듬은 글자 수). 2026-11-30 gpt-4o-mini-tts 10문장 실측이 1초에 약 5.3자라
 * 100자는 20초 안팎입니다. 첫 문장은 이보다 길어도 읽습니다. 청취 평가 뒤 다시 정합니다.
 */
export const SPOKEN_LIMIT = 100;
export const MORE_ON_SCREEN = "자세한 내용은 화면에 적어 드렸어요.";

export interface ShapedSpeech {
  /** 읽을 글. 문장 나누기(splitSentences) 앞에 넣습니다. */
  text: string;
  /** 뒤 문장을 읽지 않고 화면에 남겼는지. */
  truncated: boolean;
}

const BULLET = /^\s*(?:[-*•·▪→▶►➜]|\d{1,2}[.)])\s+/u;
/** 상담 모델이 본문에 섞어 보낸 내부 표시("grounding: documents"). 고객에게 읽지 않습니다. */
const INTERNAL_MARK = /^\s*grounding\s*:\s*[a-z_]+\s*$/iu;
const TERMINAL = /[.!?…]["'”’)]*$/u;
// 안에 괄호가 한 겹 더 있어도("(예: NH-D15 Rev. A, NH-D15 (original) 등)") 통째로 뺍니다.
const EXAMPLE_PAREN = /\s*\((?:예|예시|예를\s*들면|e\.g\.)\s*[:：.]?(?:[^()]|\([^()]*\))*\)/giu;
// 한글 낱말 바로 뒤에 붙은 영문 약자만 뺍니다: 운영체제(OS). "RTX 5070 (Ti)" 같은 모델 접미어는 남깁니다.
const ABBREVIATION_PAREN = /(?<=[가-힣])\(([A-Za-z]{2,6})\)/gu;
/** 빼면 화면과 뜻이 달라지는 괄호 말. 품절·별도 같은 조건은 읽습니다. */
const QUALIFIER =
  /품절|별도|포함|제외|불가|한정|중고|예정|권장|최소|최대|필수|선택|추가|무료|유료|할인|재고|단종|예약/u;

const PAREN = new RegExp(String.raw`\s*\(([^()]*)\)(${PARTICLE_PATTERN})?`, "gu");

/** 괄호 속을 읽을지. 숫자, 영문 모델 표기(Ti, OC), 조건 말이 있으면 읽고, 그 밖의 보충 설명은 뺍니다. */
function keepParen(inner: string): boolean {
  const value = inner.trim();
  return (
    /\d/u.test(value) || /^[A-Za-z][A-Za-z0-9 +-]{0,11}$/u.test(value) || QUALIFIER.test(value)
  );
}

function cleanLine(line: string): string {
  let text = line
    .replace(/^#{1,6}\s+/u, "")
    .replace(BULLET, "")
    .replace(/\*\*|__|`/gu, "")
    .trim();
  if (!text) return "";
  if (text.endsWith(":") || text.endsWith("：")) text = `${text.slice(0, -1).trimEnd()}.`;
  else if (!TERMINAL.test(text)) text = `${text}.`;
  return text;
}

/** 줄 단위 목록을 문장으로 잇고, 근거 표시·괄호 예시·빗금을 말하기 좋게 바꿉니다. */
export function cleanForSpeech(text: string): string {
  return (
    text
      .normalize("NFC")
      // 끊김 없는 하이픈("USB‑C")은 보통 하이픈으로 바꿔 사전 이름과 맞춥니다.
      .replace(/[\u2010\u2011]/gu, "-")
      .split(/\r?\n/u)
      .filter((line) => !INTERNAL_MARK.test(line))
      .map(cleanLine)
      .filter(Boolean)
      .join(" ")
      // 근거·참고 표시: [근거: ...], [1], [BW...:CHK-..]
      .replace(/\s*\[[^\]]*\]/gu, "")
      .replace(EXAMPLE_PAREN, "")
      // 운영체제(OS) 처럼 앞말을 영문으로 다시 적은 괄호는 뺍니다.
      .replace(ABBREVIATION_PAREN, "")
      // 남은 괄호는 보충 설명이라 뺍니다. 숫자(12GB), 모델 표기(Ti), 조건(품절·별도)이 든 괄호는 내용을 읽습니다.
      // 괄호 뒤 조사는 괄호 앞말에 맞춰 적혀 있어, 내용을 읽으면 그 끝소리에 다시 맞춥니다("원(배송비 별도)이에요").
      .replace(PAREN, (_, inner: string, particle = "") => {
        const value = inner.trim();
        return keepParen(value) ? ` ${value}${fitParticle(value, particle)}` : particle;
      })
      .replace(/[‘’“”"]/gu, "")
      // 숫자 사이 줄표는 범위(5–10만 원)로, 그 밖의 줄표는 쉼표로 읽습니다.
      .replace(/(?<=\d)\s*[—–]\s*(?=\d)/gu, "~")
      .replace(/\s*[—–]\s*/gu, ", ")
      // 낱말 사이 더하기표("SSD + 저소음 케이스")는 "플러스"가 아니라 쉼표로 읽습니다. "80+ 골드"는 그대로 둡니다.
      .replace(/\s+\+\s+/gu, ", ")
      // 화살표: "x4 → x2로"는 "x4에서 x2로", 메뉴 경로("Support → Compatibility")는 쉼표로 읽습니다.
      .replace(/\s*(?:→|->|⇒|➔|➜)\s*(?=\S*?(?:으로|로)(?![가-힣]))/gu, "에서 ")
      .replace(/\s*(?:→|->|⇒|➔|➜)\s*/gu, ", ")
      // 빗금은 날짜·분수(2026/11/30, 12/03, 1/2)와 단위(7,000MB/s)만 남기고 쉼표로 바꿉니다. 1080/1440 같은 나열도 쉼표입니다.
      .replace(/(\S*?)\s*\/\s*(?=(\S*))/gu, (_match, left: string, right: string) =>
        (/^\d{1,2}$/u.test(left) && /^\d{1,2}(?!\d)/u.test(right)) ||
        // 한 글자씩인 줄임말(I/O, A/S)은 쉼표로 나누지 않습니다.
        (/^[A-Za-z]$/u.test(left) && /^[A-Za-z](?![A-Za-z])/u.test(right)) ||
        (/^\d{4}$/u.test(left) && /^\d{1,2}\/\d{1,2}(?!\d)/u.test(right)) ||
        (/\d[A-Za-z]{1,3}$/u.test(left) && /^[a-z]{1,3}(?![A-Za-z])/u.test(right))
          ? `${left}/`
          : `${left}, `,
      )
      .replace(/\.{2,}/gu, ".")
      .replace(/([!?…])\.+/gu, "$1")
      .replace(/\s+([,.!?])/gu, "$1")
      .replace(/,\s*,/gu, ",")
      .replace(/\s{2,}/gu, " ")
      .trim()
  );
}

function sentencesOf(text: string): string[] {
  const sentences: string[] = [];
  for (const piece of text.split(/(?<=[.!?…]["'”’)]*)\s+/u)) {
    const sentence = piece.trim();
    if (!sentence) continue;
    const last = sentences.at(-1);
    // "Rev. A" 처럼 약어 뒤에서 나뉜 조각은 앞 문장에 다시 붙입니다.
    if (last !== undefined && !endsSentence(last))
      sentences[sentences.length - 1] = `${last} ${sentence}`;
    else sentences.push(sentence);
  }
  return sentences;
}

const isQuestion = (sentence: string) => /\?["'”’)]*$/u.test(sentence);

/**
 * 앞에서부터 상한까지 읽습니다. 첫 질문이 나오면 거기서 멈춥니다(되묻기가 여러 개일 때 하나만 묻습니다).
 * 뒤에 남은 글이 있으면 "화면에 적어 드렸어요"로 맺습니다. 질문으로 끝나면 붙이지 않고 질문으로 맺습니다.
 * 상한에 걸려 잘린 뒤쪽에 질문이 있으면 그 첫 질문은 상한을 넘어도 읽습니다(음성으로 묻는 말을 놓치지 않게).
 */
export function shapeForSpeech(text: string, limit = SPOKEN_LIMIT): ShapedSpeech {
  const sentences = sentencesOf(cleanForSpeech(text));
  const kept: string[] = [];
  let length = 0;
  for (const sentence of sentences) {
    if (kept.length && length + sentence.length > limit) break;
    kept.push(sentence);
    length += sentence.length + 1;
    if (isQuestion(sentence)) break;
  }
  const truncated = kept.length < sentences.length;
  if (truncated) {
    const last = kept.at(-1);
    const question =
      last && isQuestion(last) ? null : sentences.slice(kept.length).find(isQuestion);
    if (question) kept.push(question);
    else if (!last || !isQuestion(last)) kept.push(MORE_ON_SCREEN);
  }
  return { text: kept.join(" "), truncated };
}
