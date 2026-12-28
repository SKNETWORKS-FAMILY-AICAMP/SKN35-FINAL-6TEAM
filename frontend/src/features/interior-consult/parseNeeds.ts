/** 고객이 쓴 글에서 방 크기·예산·살 가구를 읽어 칸을 채운다. 규칙이고 AI 를 부르지 않는다. */
import { ROLES, type Role, type Size } from "./types";

const WORDS: Record<Role, RegExp> = {
  bed: /침대|데이베드/,
  desk: /책상|데스크/,
  chair: /의자|체어/,
  wardrobe: /옷장|장롱|붙박이장/,
  sofa: /소파|쇼파/,
  table: /테이블|식탁/,
};
const FURNITURE = ROLES.map((role) => WORDS[role].source).join("|");
const ROOM = "방|원룸|거실|공간";

const NUMBER = String.raw`(\d+(?:\.\d+)?)\s*(mm|밀리(?:미터)?|cm|센티(?:미터)?|m|미터)?`;
const TIMES = String.raw`\s*(?:x|×|\*|곱하기|by)\s*`;
const FURNITURE_SIZE = new RegExp(
  String.raw`(${FURNITURE})\s*(?:크기|치수|사이즈)?\s*[은는이가]?\s*${NUMBER}${TIMES}${NUMBER}${TIMES}${NUMBER}`,
  "gi",
);
/** "가로는 3m", "세로 4.5m" 처럼 이름 뒤에 붙는 조사 */
const LABEL_END = String.raw`\s*[은는이가]?\s*`;
/**
 * 방 크기를 말하는 세 꼴. 앞 네 묶음은 "3m x 4.5m", 다음 네 묶음은 "가로 3m 세로 4.5m",
 * 마지막 네 묶음은 "세로 4.5m 가로 3m" 이다.
 */
const SIZE = new RegExp(
  [
    String.raw`${NUMBER}\s*(?:x|×|\*|곱하기|by)\s*${NUMBER}`,
    String.raw`가로${LABEL_END}${NUMBER}[^0-9]{0,8}세로${LABEL_END}${NUMBER}`,
    String.raw`세로${LABEL_END}${NUMBER}[^0-9]{0,8}가로${LABEL_END}${NUMBER}`,
  ].join("|"),
  "gi",
);
const PASSAGE = new RegExp(String.raw`(?:통로|지나다닐|지나갈)[^0-9]{0,10}${NUMBER}`, "i");

const ROOM_BEFORE = new RegExp(
  String.raw`(?:${ROOM})\s*(?:크기|사이즈|치수)?\s*[은는이가을를]?\s*$`,
);
const ROOM_AFTER = new RegExp(
  String.raw`^\s*(?:짜리|크기|사이즈|정도)?\s*(?:의|되는|인)?\s*(?:${ROOM})`,
);
/** "160x200 침대", "160x200짜리 퀸 침대" */
const FURNITURE_AFTER = new RegExp(
  String.raw`^\s*(?:짜리|크기의?|사이즈의?)?\s+(?:[^\s,.]{1,6}\s+)?(?:${FURNITURE})`,
);
const NOUN = new RegExp(`(${FURNITURE})|(?:${ROOM})`, "g");

export const ROOM_MIN = 1500;
export const ROOM_MAX = 8000;
/** 짧은 쪽이 이보다 길면 가구 이름이 근처에 있어도 방으로 본다 */
const WIDER_THAN_FURNITURE = 2300;
/** 긴 쪽이 이보다 짧으면 방이라는 말 없이는 방으로 보지 않는다. 매트리스 크기다 */
const MATTRESS = 2200;

export interface Needs {
  room: { width: number; depth: number } | null;
  budget: number | null;
  budgetDelta?: number;
  passage: number | null;
  add: Role[];
  remove: Role[];
  /** 이미 집에 있다고 한 가구. 크기를 모르니 놓지는 않는다 */
  owned: Role[];
  ownedSizes?: Partial<Record<Role, Size>>;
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

/**
 * 네모 하나가 방 크기인가. 방이라고 말했으면 named, 말은 없지만 방 같으면 guess.
 * 가로와 세로를 짚어 말한 큰 크기는 가구 이름이 곁에 없으면 named 로 본다. 이미 잰 방도 바꾼다.
 */
function roomness(before: string, after: string, short: number, long: number, labelled: boolean) {
  if (ROOM_BEFORE.test(before) || ROOM_AFTER.test(after)) return "named";
  const wide = short >= WIDER_THAN_FURNITURE;
  if (!wide && FURNITURE_AFTER.test(after)) return null;
  const last = [...before.matchAll(NOUN)].at(-1);
  if (!last) {
    if (long <= MATTRESS) return null;
    return labelled && wide && !FURNITURE_AFTER.test(after) ? "named" : "guess";
  }
  if (!last[1]) return "named";
  // "침대 90x200" 은 가구, "침대 놓을 건데 300x400" 은 방이다.
  const gap = before.length - last.index - last[0].length;
  return wide && gap > 4 ? "guess" : null;
}

const ROOM_PAIR =
  /(?:침실|방)\s*(?:크기|사이즈|치수)?\s*[은는이가]?\s*(\d+(?:\.\d+)?)\s*[,×x*]\s*(\d+(?:\.\d+)?)(?![\d.])/gi;
const LENGTH_UNIT = "(mm|밀리미터|cm|센티(?:미터)?|m|미터)";
const UNIT_ANSWER = new RegExp(
  String.raw`^(?:(?:네|당연히)[,\s]+)*(?:(\d+(?:\.\d+)?)\s*[,×x*]\s*(\d+(?:\.\d+)?)\s*)?${LENGTH_UNIT}\s*(?:지요|지|죠|이에요|예요|에요|입니다|요)?(?:[,\s]+당연히)?(?=\s*(?:$|[.!]|,\s+|그리고\s))`,
  "i",
);
export type PreviousTurn = { question: string; reply: string };

function readRoom(text: string, known: boolean, previous?: PreviousTurn): Needs["room"] {
  const bare =
    /^(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*(mm|cm|m|밀리미터|센티미터|미터)?[.!]?$/i.exec(
      text.trim(),
    );
  if (
    bare &&
    (!known || (previous && /방.{0,8}(?:크기|치수)/.test(previous.reply))) &&
    !(
      previous &&
      /(?:예산|가구.{0,5}치수|(?:침대|책상|소파|옷장|의자|식탁).{0,5}(?:크기|치수)).{0,16}(?:얼마|알려|말씀|인가)/.test(
        previous.reply,
      )
    )
  ) {
    text = `방 ${bare[1]}×${bare[2]}${bare[3] ?? "cm"}`;
  }
  const answer = UNIT_ANSWER.exec(text.trim());
  if (answer && previous && /단위|(?:cm|mm)인지/i.test(previous.reply)) {
    const pairs = [...previous.question.matchAll(ROOM_PAIR)].filter(
      (pair) =>
        !/^\s*(?:[,×x*]\s*\d|[a-z]|밀리|센티|미터|만?\s*원)/i.test(
          previous.question.slice(pair.index + pair[0].length),
        ),
    );
    if (pairs.length === 1) {
      const [, w, d] = pairs[0];
      const echoed = [...previous.reply.matchAll(/(\d+(?:\.\d+)?)\s*[,×x*]\s*(\d+(?:\.\d+)?)/gi)];
      if (
        /방\s*(?:크기|치수)?\s*단위/.test(previous.reply) ||
        (echoed.some((pair) => pair[1] === w && pair[2] === d) &&
          !/(?:책상|침대|의자|옷장|소파|식탁)\s*(?:크기|치수)?\s*단위/.test(previous.reply))
      ) {
        text = `방 ${answer[1] ?? w}×${answer[2] ?? d}${answer[3]}. ${text}`;
      }
    }
  }
  // 쉼표가 들어간 금액은 치수로 해석하지 않는다.
  text = text.replace(ROOM_PAIR, (original, w: string, d: string, offset: number) => {
    if (!original.includes(",")) return original;
    const rest = text.slice(offset + original.length);
    if (new RegExp(String.raw`^\s*${LENGTH_UNIT}(?![a-z])`, "i").test(rest)) return `방 ${w}×${d}`;
    if (/^\s*(?:[,×x*]\s*\d|[a-z]|만|천|원)/i.test(rest)) return original;
    return `방 ${w}×${d}cm`;
  });
  for (const match of text.matchAll(SIZE)) {
    const labelled = !match[1];
    const [first, firstUnit, second, secondUnit] = match[1]
      ? match.slice(1, 5)
      : match[5]
        ? match.slice(5, 9)
        : match.slice(9, 13);
    const a = toMm(first, firstUnit ?? secondUnit);
    const b = toMm(second, secondUnit ?? firstUnit);
    // 세로를 먼저 말했으면 첫 수가 세로다.
    const [width, depth] = labelled && !match[5] ? [b, a] : [a, b];
    const [short, long] = [Math.min(width, depth), Math.max(width, depth)];
    if (short < ROOM_MIN || long > ROOM_MAX) continue;
    const end = match.index + match[0].length;
    const found = roomness(
      text.slice(Math.max(0, match.index - 14), match.index),
      text.slice(end, end + 16),
      short,
      long,
      labelled,
    );
    // 이미 잰 방은 방이라고 말했을 때만 바꾼다.
    if (found === "named" || (found && !known)) return { width, depth };
  }
  return null;
}

/** "1,200만", "30만 5천", "30만 5000원" */
const TENS = String.raw`(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*만(?:\s*(\d(?:\.\d)?)\s*천|\s*(\d{1,4})(?=\s*원))?`;
const MONEY = new RegExp(String.raw`(?:${TENS}\s*원?|(\d{1,3}(?:,\d{3})+|\d+)\s*(천\s*)?원)`, "g");
const COST =
  /(?:배송비|설치비|조립비|운송비|판매가|가격|상품가|물건값|잔액|차액)(?:은|는|이|가|을|를)?\s*$/;
const LIMIT = /(?:예산|한도)(?:만|은|는|이|가|을|를)?\s*$/;

function readBudget(text: string): Pick<Needs, "budget" | "budgetDelta"> {
  const amounts = [...text.matchAll(MONEY)].filter((m) => !COST.test(text.slice(0, m.index)));
  // 범위나 정정은 뒤의 금액을 쓰고, 여러 금액이 섞이면 명시한 예산을 우선한다.
  const [first, second] = amounts;
  const range =
    second &&
    /^\s*(?:~|-|에서|부터|말고|대신)\s*$/.test(
      text.slice(first.index + first[0].length, second.index),
    );
  const match = range ? second : (amounts.find((m) => LIMIT.test(text.slice(0, m.index))) ?? first);
  if (!match) return { budget: null };
  const [, man, thousands, rest, plain, thousandUnit] = match;
  const amount = man
    ? Math.round(
        Number(man.replaceAll(",", "")) * 10_000 +
          Number(thousands ?? 0) * 1000 +
          Number(rest ?? 0),
      )
    : Number(plain.replaceAll(",", "")) * (thousandUnit ? 1000 : 1);
  const suffix = text.slice(match.index + match[0].length).trimStart();
  if (
    !amount ||
    amount > 10 ** 15 ||
    /^(?:이?면|이라면|맞(?:죠|지|나요))/.test(suffix) ||
    /^(?:으로|로|만큼|더|을|를)?\s*(?:줄이|낮추|깎으?|내리|올리|늘리|추가하)(?:면|지\s*(?:마|말|않))/.test(
      suffix,
    )
  )
    return { budget: null };
  // "10만 원으로 줄여"는 새 총액, "10만 원 줄여"는 현재 예산에서 뺄 금액이다.
  const change =
    /^(?:만큼|을|를)?\s*(?:더\s*)?(줄여|줄이|낮춰|낮추|깎|내려|내리|올려|올리|늘려|늘리|추가)/.exec(
      suffix,
    );
  if (change) {
    return { budget: null, budgetDelta: /^(올|늘|추가)/.test(change[1]) ? amount : -amount };
  }
  return { budget: amount };
}

const JOINED = /^\s*(?:이?랑|[와과]|하고|및|그리고|[,·/])?\s*$/;
/** 가구가 아니라 그 가구의 배치나 설치를 말한 것 */
const ABOUT =
  /^\s*(?:의\s*)?(?:가격|판매가|설치|배송|조립|배치(?!하고\s*싶|할)|머리|문|서랍|앞|옆|뒤|위치|자리)/;
const LEAVE_OUT = /빼|제외|말고|없이|필요\s*없|필요하지\s*않|안\s*(?:사|살)|사지\s*않/;
const OWNED = /이미|쓰던|쓰고\s*있|보유|가지고|갖고|집에\s*있|있(?:고|는데|어요|어서|습니다|음)/;
/** "침대를 어디에 두면 좋을까요?" 처럼 묻기만 한 가구는 살 가구로 옮기지 않는다 */
const ASKING = /\?|까요|나요|어때|어떻|어디|언제|왜/;
const BUYING =
  /사(?:려|고|야|요|줘|자)|살\s*(?:건|거|게|래|까|수|가구|예정|생각)|구매|구입|추가|골라|고를|추천|찾|견적|예산|안에서/;
const NEEDED = /(?<!얼마나\s*)필요(?!\s*없|하지\s*않)/;
const PLACING =
  /(?:놓|넣|배치하)고\s*싶|놓으려|놓을|넣으려|넣을|배치할|들이|들일|들어갈|원해|원합|할게|할래/;
/** 이름만 적은 것: "침대, 책상이요", "책상 하나 주세요" */
const LISTED =
  /^\s*[은는이가을를도만]?\s*(?:하나|[한두]\s*개|\d\s*개)?\s*(?:이?요|이?에요|예요|입니다|주세요|부탁\S*)?\s*[.!,]*\s*$/;

type Wish = "add" | "remove" | "owned" | null;

function wishOf(tail: string, text: string): Wish {
  if (ABOUT.test(tail)) return null;
  const asking = ASKING.test(tail) && !/[주줄]/.test(tail);
  if (LEAVE_OUT.test(tail.slice(0, 14))) return asking ? null : "remove";
  if (OWNED.test(tail) && !asking) return "owned";
  if (BUYING.test(text) || NEEDED.test(text)) return "add";
  if (ASKING.test(text)) return null;
  return PLACING.test(text) || LISTED.test(tail) ? "add" : null;
}

function readWishes(text: string): Pick<Needs, "add" | "remove" | "owned"> {
  const found = ROLES.flatMap((role) =>
    [...text.matchAll(new RegExp(WORDS[role].source, "g"))].map((match) => ({
      role,
      from: match.index,
      to: match.index + match[0].length,
    })),
  ).sort((a, b) => a.from - b.from);
  const wishes = new Map<Role, Wish>();
  let next: Wish = null;
  for (let index = found.length - 1; index >= 0; index -= 1) {
    const { role, to } = found[index];
    const tail = text.slice(to, found[index + 1]?.from);
    // "침대랑 책상은 빼 주세요" 는 둘 다 뺀다.
    next = index < found.length - 1 && JOINED.test(tail) ? next : wishOf(tail, text);
    // 같은 가구를 두 번 말했으면 뒤의 말을 따른다.
    if (!wishes.get(role)) wishes.set(role, next);
  }
  const all = (kind: Wish) => ROLES.filter((role) => wishes.get(role) === kind);
  return { add: all("add"), remove: all("remove"), owned: all("owned") };
}

export const mentionedRoles = (text: string) => ROLES.filter((role) => WORDS[role].test(text));

/** known: 고객이 방 크기를 이미 적었는가 */
export function parseNeeds(
  text: string,
  known = false,
  previous?: PreviousTurn,
  own: Partial<Record<Role, Partial<Size>>> = {},
): Needs {
  const passage = PASSAGE.exec(text);
  const passageMm = passage ? toMm(passage[1], passage[2] ?? "cm") : null;
  const wishes = readWishes(text);
  const ownedSizes: Needs["ownedSizes"] = {};
  if (!ASKING.test(text) && !/(?:라면|이라면|이면|다고\s*치)/.test(text)) {
    for (const match of text.matchAll(FURNITURE_SIZE)) {
      const [, name, w, wu, d, du, h, hu] = match;
      const role = mentionedRoles(name)[0];
      if (
        !(own[role] || wishes.owned.includes(role)) ||
        wishes.add.includes(role) ||
        wishes.remove.includes(role)
      )
        continue;
      const unit = hu ?? du ?? wu ?? "cm";
      const size = {
        width: toMm(w, wu ?? unit),
        depth: toMm(d, du ?? unit),
        height: toMm(h, hu ?? unit),
      };
      if (Object.values(size).every((mm) => mm >= 200 && mm <= 4000)) ownedSizes[role] = size;
    }
  }
  return {
    room: readRoom(text.replace(FURNITURE_SIZE, "$1"), known, previous),
    ...readBudget(text),
    passage: passageMm && passageMm >= 300 && passageMm <= 1500 ? passageMm : null,
    ...wishes,
    ...(Object.keys(ownedSizes).length && { ownedSizes }),
  };
}
