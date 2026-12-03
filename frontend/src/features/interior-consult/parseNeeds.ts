/** 고객이 쓴 글에서 방 크기·예산·살 가구를 읽어 칸을 채운다. 규칙이고 AI 를 부르지 않는다. */
import { ROLES, type Role } from "./types";

const WORDS: Record<Role, RegExp> = {
  bed: /침대|데이베드/,
  desk: /책상|데스크/,
  chair: /의자|체어/,
  wardrobe: /옷장|장롱|붙박이장/,
  sofa: /소파|쇼파/,
  table: /테이블|식탁/,
};

const NUMBER = String.raw`(\d+(?:\.\d+)?)\s*(mm|밀리|cm|센티(?:미터)?|m|미터)?`;
const PAIR = new RegExp(String.raw`${NUMBER}\s*(?:x|×|\*|곱하기|by)\s*${NUMBER}`, "i");
const NAMED = new RegExp(String.raw`가로\s*${NUMBER}[^0-9]{0,8}세로\s*${NUMBER}`, "i");
const PASSAGE = new RegExp(String.raw`(?:통로|지나다닐|지나갈)[^0-9]{0,10}${NUMBER}`, "i");
const ROOM_WORD = /방|원룸|거실|공간/;

export const ROOM_MIN = 1500;
export const ROOM_MAX = 8000;

export interface Needs {
  room: { width: number; depth: number } | null;
  budget: number | null;
  passage: number | null;
  add: Role[];
  remove: Role[];
}

function toMm(value: string, unit: string | undefined) {
  const number = Number(value);
  if (/^(mm|밀리)/i.test(unit ?? "")) return Math.round(number);
  if (/^(cm|센티)/i.test(unit ?? "")) return Math.round(number * 10);
  if (unit) return Math.round(number * 1000);
  // 단위가 없으면 사람이 흔히 쓰는 크기로 본다: 3 → 3m, 300 → 300cm, 3000 → 3000mm
  if (number < 10) return Math.round(number * 1000);
  return Math.round(number < 1000 ? number * 10 : number);
}

function readRoom(text: string): Needs["room"] {
  const match = NAMED.exec(text) ?? PAIR.exec(text);
  if (!match) return null;
  // "침대 90x200" 처럼 가구 크기를 말한 것은 방으로 보지 않는다.
  const before = text.slice(Math.max(0, match.index - 12), match.index);
  if (ROLES.some((role) => WORDS[role].test(before)) && !ROOM_WORD.test(before)) return null;
  const [, first, firstUnit, second, secondUnit] = match;
  const width = toMm(first, firstUnit ?? secondUnit);
  const depth = toMm(second, secondUnit ?? firstUnit);
  const real = (size: number) => size >= ROOM_MIN && size <= ROOM_MAX;
  return real(width) && real(depth) ? { width, depth } : null;
}

function readBudget(text: string) {
  const tens = /(\d+(?:\.\d+)?)\s*만\s*원?/.exec(text);
  if (tens) return Math.round(Number(tens[1]) * 10_000);
  const plain = /(\d{1,3}(?:,\d{3})+|\d{5,9})\s*원/.exec(text);
  return plain ? Number(plain[1].replaceAll(",", "")) : null;
}

/** "침대를 어디에 두면 좋을까요?" 처럼 묻기만 한 가구는 살 가구로 옮기지 않는다 */
const ASKING = /\?|까요|나요|어때|어떻|어디|언제|왜/;
const BUYING = /살|사려|사고|구매|구입|필요|추가|골라|추천|찾|견적|예산|안에서/;

export function parseNeeds(text: string): Needs {
  const mentioned = ASKING.test(text) && !BUYING.test(text);
  const add: Role[] = [];
  const remove: Role[] = [];
  for (const role of ROLES) {
    const found = new RegExp(`(?:${WORDS[role].source})(.{0,8})`).exec(text);
    if (!found) continue;
    if (/^\s*[은는이가을를도]?\s*(?:빼|제외|말고|없이|필요\s*없|안\s*사)/.test(found[1]))
      remove.push(role);
    else if (!mentioned) add.push(role);
  }
  const passage = PASSAGE.exec(text);
  const passageMm = passage ? toMm(passage[1], passage[2] ?? "cm") : null;
  return {
    room: readRoom(text),
    budget: readBudget(text),
    passage: passageMm && passageMm >= 300 && passageMm <= 1500 ? passageMm : null,
    add,
    remove,
  };
}
