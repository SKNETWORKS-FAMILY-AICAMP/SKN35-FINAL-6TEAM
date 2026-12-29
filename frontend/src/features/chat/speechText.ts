/**
 * 읽기용 글. 화면 글은 그대로 두고, 소리 내어 읽을 문장만 말로 바꿉니다.
 * 순서: 상품 이름 사전(서버가 내려 줌) → 범위 → 월·고유어 수사 → 단위·큰 수 → 영문+숫자 모델 번호 → 남은 수 → 짧은 약어 → 기호.
 * 사전에 없는 상품 단어는 여기 두지 않습니다(상품 지식은 백엔드 domains/ 에 있습니다).
 * 단위도 같습니다. 여기에는 여러 도메인이 같이 쓰는 단위만 두고, 도메인 단위("GB/s", "평")는
 * 사전에 unit 항목으로 받아 공통 표에 더합니다. 새 도메인은 이 파일을 고치지 않고 사전만 내려 주면 됩니다.
 *
 * keepNames(서버 음성용)는 영문 이름을 원문대로 두고 숫자만 말로 바꿉니다.
 * 서버 합성기는 영문 제품명은 자연스럽게 읽지만, 쉼표가 든 가격("1,089,000원")은 자주 틀리게 읽었습니다.
 */

export interface SpokenOptions {
  /** 영문 이름·약어는 그대로 두고 수·가격·단위·모델 번호의 숫자만 말로 바꿉니다. */
  keepNames?: boolean;
}

export interface ReadingEntry {
  text: string;
  spoken: string;
  /** 바로 뒤 숫자를 한 자리씩 읽는 이름("RTX 5070" → "알티엑스 오공칠공"). */
  prefix?: boolean;
  /** 이름이 아니라 수 바로 뒤의 단위("7,000MB/s" → "칠천 메가바이트 퍼 세컨드"). 공통 단위 표에 더합니다. */
  unit?: boolean;
}

const SINO = ["영", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구"];
const MODEL_DIGIT = ["공", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구"];
const NATIVE_ONES = ["", "한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉"];
const NATIVE_TENS = ["", "열", "스물", "서른", "마흔", "쉰", "예순", "일흔", "여든", "아흔"];
const MONTHS = [
  "",
  "일월",
  "이월",
  "삼월",
  "사월",
  "오월",
  "유월",
  "칠월",
  "팔월",
  "구월",
  "시월",
  "십일월",
  "십이월",
];
const LETTERS: Record<string, string> = {
  A: "에이",
  B: "비",
  C: "씨",
  D: "디",
  E: "이",
  F: "에프",
  G: "지",
  H: "에이치",
  I: "아이",
  J: "제이",
  K: "케이",
  L: "엘",
  M: "엠",
  N: "엔",
  O: "오",
  P: "피",
  Q: "큐",
  R: "알",
  S: "에스",
  T: "티",
  U: "유",
  V: "브이",
  W: "더블유",
  X: "엑스",
  Y: "와이",
  Z: "제트",
};
/**
 * 여러 도메인이 같이 쓰는 숫자 뒤 단위. 도메인 단위는 사전의 unit 항목으로 받아 더합니다(unitTable).
 * "m", "kg" 처럼 영문 낱말과 헷갈리기 쉬운 짧은 단위는 그 단위를 쓰는 도메인만 더합니다.
 */
const BASE_UNITS: [string, string][] = [
  ["GHz", "기가헤르츠"],
  ["MHz", "메가헤르츠"],
  ["Hz", "헤르츠"],
  ["TB", "테라"],
  ["GB", "기가"],
  ["MB", "메가"],
  ["kW", "킬로와트"],
  ["W", "와트"],
  ["mm", "밀리"],
  ["cm", "센티"],
  ["ms", "밀리초"],
  ["dB", "데시벨"],
  ["°C", "도"],
  ["℃", "도"],
  ["%", "퍼센트"],
  ["V", "볼트"],
];
/** 고유어로 읽는 단위와 그 상한. "10대 사용자"(나이대)처럼 한자어가 맞는 경우는 뒤 말로 가립니다. */
const COUNTERS: [string, number][] = [
  ["번째", 99],
  ["시간", 99],
  ["군데", 99],
  ["가지", 99],
  ["마리", 99],
  ["개(?!월)", 99],
  ["명", 99],
  ["살", 99],
  ["장", 99],
  ["달", 99],
  ["시", 12],
  ["대(?!\\s?(?:초반|중반|후반|사용자|게이머|유저|고객|학생|직장인|남성|여성|남녀))", 99],
];
const SCALE: Record<string, number> = { 십: 10, 백: 100, 천: 1000, 만: 1e4, 억: 1e8, 조: 1e12 };

const NUM = String.raw`(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?`;
/** 앞이 글자·숫자·소수점이 아닌 곳에서만 수를 봅니다. */
const START = String.raw`(?<![A-Za-z0-9.,])`;
/** 빼기 부호: 문장 처음이나 공백·괄호 뒤의 '-'. 단어 사이 하이픈은 부호가 아닙니다. */
const SIGN = String.raw`(?:(?<=^|[\s(])(-))?`;

const escape = (value: string) => value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

type UnitTable = readonly (readonly [string, string])[];

/** 공통 단위에 도메인 단위를 더합니다. 같은 단위면 도메인 읽기가 이깁니다. 긴 것부터 맞추도록 정렬합니다. */
function unitTable(domainUnits: readonly ReadingEntry[]): UnitTable {
  const table = new Map<string, readonly [string, string]>();
  for (const [unit, spoken] of BASE_UNITS) table.set(unit.toLowerCase(), [unit, spoken]);
  for (const entry of domainUnits) table.set(entry.text.toLowerCase(), [entry.text, entry.spoken]);
  return [...table.values()].sort((a, b) => b[0].length - a[0].length);
}

function group(value: number): string {
  const units = ["", "십", "백", "천"];
  let out = "";
  for (let place = 3; place >= 0; place--) {
    const digit = Math.floor(value / 10 ** place) % 10;
    if (digit === 0) continue;
    out += (digit === 1 && place > 0 ? "" : SINO[digit]) + units[place];
  }
  return out;
}

/** 한자어 수. 만 단위로 띄웁니다("1800000" → "백팔십만"). */
export function sinoNumber(value: number): string {
  if (!Number.isFinite(value)) return String(value);
  if (value === 0) return "영";
  const parts: string[] = [];
  const rest = Math.floor(Math.abs(value));
  for (const [size, name] of [
    [1e12, "조"],
    [1e8, "억"],
    [1e4, "만"],
    [1, ""],
  ] as const) {
    const chunk = Math.floor(rest / size) % 10000;
    if (chunk === 0) continue;
    parts.push((chunk === 1 && size === 1e4 ? "" : group(chunk)) + name);
  }
  return (value < 0 ? "마이너스 " : "") + parts.join(" ");
}

function readNumber(raw: string): string {
  const plain = raw.replace(/,/g, "");
  const [whole, fraction] = plain.split(".");
  const head = sinoNumber(Number(whole));
  if (fraction === undefined) return head;
  return `${head} 점 ${[...fraction].map((digit) => SINO[Number(digit)]).join("")}`;
}

function modelDigits(digits: string): string {
  return [...digits].map((digit) => MODEL_DIGIT[Number(digit)]).join("");
}

function nativeCount(value: number): string {
  if (value === 20) return "스무";
  return NATIVE_TENS[Math.floor(value / 10)] + NATIVE_ONES[value % 10];
}

function letters(word: string): string {
  return [...word.toUpperCase()].map((letter) => LETTERS[letter] ?? letter).join("");
}

function sorted(dictionary: readonly ReadingEntry[]): ReadingEntry[] {
  return [...dictionary]
    .filter((entry) => !entry.unit && entry.text.trim() && entry.spoken.trim())
    .sort((a, b) => b.text.length - a.text.length);
}

/** 바꾼 말 앞뒤는 영문·숫자와 붙어 있을 때만 띄웁니다. 조사는 붙여 둡니다("CPU는" → "씨피유는"). */
function padded(spoken: string, whole: string, start: number, end: number): string {
  const before = /[A-Za-z0-9]/.test(whole[start - 1] ?? "") ? " " : "";
  const after = /[A-Za-z0-9]/.test(whole[end] ?? "") ? " " : "";
  return before + spoken + after;
}

/** keepNames 면 이름은 원문대로 두고, prefix 이름 뒤 숫자만 한 자리씩 읽습니다("RTX 5070" → "RTX 오공칠공"). */
function applyDictionary(
  text: string,
  dictionary: readonly ReadingEntry[],
  keepNames = false,
): string {
  const entries = keepNames ? dictionary.filter((entry) => entry.prefix) : dictionary;
  if (!entries.length) return text;
  const byKey = new Map(entries.map((entry) => [entry.text.toLowerCase(), entry]));
  const pattern = new RegExp(
    String.raw`(?<![A-Za-z0-9])(${entries.map((entry) => escape(entry.text)).join("|")})(?![A-Za-z])(?:(\s*)(\d+)(?!\d|[.,]\d))?`,
    "gi",
  );
  return text.replace(
    pattern,
    (
      match,
      name: string,
      space: string | undefined,
      digits: string | undefined,
      offset: number,
    ) => {
      const entry = byKey.get(name.toLowerCase());
      if (!entry) return match;
      const end = offset + match.length;
      if (keepNames) {
        if (digits === undefined) return match;
        return padded(`${name} ${modelDigits(digits)}`, text, offset, end);
      }
      if (digits === undefined) return padded(entry.spoken, text, offset, end);
      if (entry.prefix) {
        return padded(`${entry.spoken} ${modelDigits(digits)}`, text, offset, end);
      }
      return padded(entry.spoken, text, offset, offset) + ` ${space ?? ""}${digits}`;
    },
  );
}

/**
 * 짧은 영문 사전 이름 바로 앞의 네 자리 수는 모델 번호로 한 자리씩 읽습니다("5070 Ti" → "오공칠공 Ti").
 * 앞에 RTX 같은 이름이 없어도 "오천칠십"으로 읽지 않게 합니다. 사전보다 먼저 봅니다.
 */
function readNumbersBeforeNames(text: string, entries: readonly ReadingEntry[]): string {
  const names = entries
    .filter((entry) => /^[A-Za-z]{2,5}$/.test(entry.text))
    .map((entry) => escape(entry.text));
  if (!names.length) return text;
  return text.replace(
    new RegExp(
      String.raw`(?<![A-Za-z0-9.,])(\d{4})(?=\s?(?:${names.join("|")})(?![A-Za-z]))`,
      "gi",
    ),
    (_match, digits: string, at: number, whole: string) =>
      modelDigits(digits) + (/[A-Za-z]/.test(whole[at + digits.length] ?? "") ? " " : ""),
  );
}

/** "5~10만 원" → "5만 원에서 10만 원". 단위를 양쪽에 붙여 "오에서 십만 원"으로 들리지 않게 합니다. */
function expandRanges(text: string, units: UnitTable): string {
  const tail = [
    ...Object.keys(SCALE),
    // 돈 '원'만. 다음 말의 첫 글자("원룸", "원하시면")는 단위로 가져가지 않습니다.
    "원(?=$|[^가-힣]|[이은을의도대])",
    ...units.map(([unit]) => escape(unit)),
    ...COUNTERS.map(([counter]) => counter),
  ];
  const pattern = new RegExp(
    String.raw`${START}(${NUM})\s*[~∼-]\s*(${NUM})((?:\s?(?:${tail.join("|")}))+)?`,
    "g",
  );
  return text.replace(pattern, (match, from: string, to: string, tail?: string) => {
    if (match.includes("-") && !tail) return match;
    const suffix = tail ?? "";
    return `${from}${suffix}에서 ${to}${suffix}`;
  });
}

function readMonthsAndCounters(text: string): string {
  let out = text.replace(new RegExp(String.raw`${START}(\d{1,2})월`, "g"), (match, raw: string) => {
    const month = Number(raw);
    return month >= 1 && month <= 12 ? MONTHS[month] : match;
  });
  for (const [counter, limit] of COUNTERS) {
    out = out.replace(
      new RegExp(String.raw`${START}(\d{1,2})\s?(${counter})`, "g"),
      (match, raw: string, word: string) => {
        const value = Number(raw);
        return value >= 1 && value <= limit ? `${nativeCount(value)} ${word}` : match;
      },
    );
  }
  return out;
}

/** 앞말에 받침이 있을 때와 없을 때의 조사 모양. 긴 것부터 맞춥니다. */
const PARTICLE_SHAPES: readonly (readonly [string, string])[] = [
  ["이에요", "예요"],
  ["이었", "였"],
  ["이라", "라"],
  ["이랑", "랑"],
  ["이든", "든"],
  ["이나", "나"],
  ["으로", "로"],
  ["을", "를"],
  ["은", "는"],
  ["과", "와"],
  ["이", "가"],
];
/** 받침 뒤에서만 "이"를 붙이는 말. 받침이 없으면 "기가이고", "기가고"가 다 자연스러워 그대로 둡니다. */
const NEEDS_I = /^(?:고|며|지만|죠|니까|네요)/;
/** 영문·숫자 바로 뒤에 붙은 조사. "가능", "이상"처럼 다른 말의 첫 글자는 아닙니다. */
export const PARTICLE_PATTERN = String.raw`(?:이었|였|(?:이에요|예요|[은는을를이가]|(?:으로|[로과와])(?:는|도|만|서|부터|까지)?|이?라(?:(?:서|면|고|도)요?|는)?|이?[나랑]|이?든지?|고|며|지만|죠|니까|네요)(?![가-힣]))`;
/** 조사 자리 표시. 화면 글에 나오지 않는 글자입니다. */
const JOINT = "\uE000";
const BEFORE_PARTICLE = new RegExp(`(?<=[A-Za-z0-9%℃])(?=${PARTICLE_PATTERN})`, "g");
const JOINED_PARTICLE = new RegExp(`(.?)${JOINT}(${PARTICLE_PATTERN})`, "gu");

/**
 * 조사를 실제로 읽는 말의 끝소리에 맞춥니다("144FPS로"는 "프레임으로", "12GB이라서"는 "기가라서").
 * 끝이 한글이 아니면 읽는 소리를 몰라 그대로 둡니다.
 */
export function fitParticle(spoken: string, particle: string): string {
  const code = spoken.charCodeAt(spoken.length - 1) - 0xac00;
  if (!(code >= 0 && code < 11172)) return particle;
  const final = code % 28;
  if (NEEDS_I.test(particle)) return final ? `이${particle}` : particle;
  for (const [closed, open] of PARTICLE_SHAPES) {
    const written = [closed, open].find((shape) => particle.startsWith(shape));
    if (!written) continue;
    // "로"는 ㄹ 받침 뒤에서도 그대로입니다("데시벨로").
    const fitted = final && !(open === "로" && final === 8) ? closed : open;
    return fitted + particle.slice(written.length);
  }
  return particle;
}

function readScaledAndUnits(text: string, table: UnitTable): string {
  // "180만", "2천만", "1.2만", "1억" 처럼 한글 큰 수 단위가 붙은 수.
  let out = text.replace(
    new RegExp(String.raw`${START}${SIGN}(${NUM})\s?((?:십|백|천)?(?:조|억|만)|천|백)`, "g"),
    (_match, sign: string | undefined, raw: string, scale: string) => {
      const factor = [...scale].reduce((product, word) => product * (SCALE[word] ?? 1), 1);
      const value = Number(raw.replace(/,/g, "")) * factor;
      const rounded = Math.round(value);
      const spoken =
        Math.abs(value - rounded) < 1e-6 ? sinoNumber(rounded) : `${readNumber(raw)}${scale}`;
      return `${sign ? "마이너스 " : ""}${spoken}`;
    },
  );
  const units = table.map(([unit]) => escape(unit)).join("|");
  const spokenUnit = new Map(table.map(([unit, spoken]) => [unit.toLowerCase(), spoken]));
  out = out.replace(
    new RegExp(String.raw`${START}${SIGN}(${NUM})\s?(${units})(?![A-Za-z])`, "gi"),
    (match, sign: string | undefined, raw: string, unit: string) => {
      const spoken = spokenUnit.get(unit.toLowerCase());
      return spoken ? `${sign ? "마이너스 " : ""}${readNumber(raw)} ${spoken}` : match;
    },
  );
  return out;
}

/**
 * 영문과 붙은 숫자("14600K", "9800X3D", "B650"): 세 자리 이상 숫자는 한 자리씩, 영문은 사전이나 글자 이름으로.
 * keepNames 면 영문과 짧은 숫자는 그대로 둡니다("9800X3D" → "구팔공공 X3D", "DDR5" 는 그대로).
 */
function readModelTokens(
  text: string,
  entries: readonly ReadingEntry[],
  keepNames = false,
): string {
  const pieces = entries.filter((entry) => /^[A-Za-z0-9]+$/.test(entry.text));
  return text.replace(
    /(?<![A-Za-z0-9])(?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]+(?![A-Za-z0-9])/g,
    (token) => {
      if (keepNames) {
        return token
          .replace(/\d{3,}/g, (digits) => ` ${modelDigits(digits)} `)
          .replace(/\s+/g, " ")
          .trim();
      }
      const parts: string[] = [];
      let index = 0;
      while (index < token.length) {
        const rest = token.slice(index);
        const digits = /^\d+/.exec(rest)?.[0];
        if (digits) {
          parts.push(digits.length >= 3 ? modelDigits(digits) : sinoNumber(Number(digits)));
          index += digits.length;
          continue;
        }
        const known = pieces.find((entry) =>
          rest.toLowerCase().startsWith(entry.text.toLowerCase()),
        );
        if (known) {
          parts.push(known.spoken);
          index += known.text.length;
          continue;
        }
        const word = /^[A-Za-z]+/.exec(rest)?.[0] ?? rest[0];
        parts.push(letters(word));
        index += word.length;
      }
      return parts.join(" ");
    },
  );
}

/** 수 뒤에 붙여 읽는 조사. 띄우면 "5.3이" 가 "오 점 삼 이"(5.32)로 들립니다. */
const PARTICLE = /[이가은는을를와과의에로]/;

function readPlainNumbers(text: string, keepNames = false): string {
  // 바로 뒤에 한글이 붙으면 띄웁니다("2번" 이 "이번" 으로 들리지 않게). 조사는 붙입니다.
  // keepNames 면 영문이 바로 붙은 수("6E", "4K")는 이름으로 보고 그대로 둡니다.
  const tail = keepNames ? "(?![0-9A-Za-z])" : "(?![0-9])";
  return text.replace(
    new RegExp(String.raw`${START}${SIGN}(${NUM})${tail}(?=([가-힣])?)`, "g"),
    (_match, sign: string | undefined, raw: string, next?: string) =>
      `${sign ? "마이너스 " : ""}${readNumber(raw)}${next && !PARTICLE.test(next) ? " " : ""}`,
  );
}

/**
 * 영문이 낀 단어 사이 하이픈은 띄어 읽습니다("i5-14600K", "DDR5-6000"). 숫자끼리는 범위로 남깁니다.
 * keepNames 면 숫자 앞 하이픈만 띄웁니다("Wi-Fi", "Micro-ATX" 는 이름이라 그대로).
 */
function splitHyphens(text: string, keepNames = false): string {
  if (keepNames) return text.replace(/(?<=[A-Za-z][A-Za-z0-9]*)-(?=\d)/g, " ");
  return text
    .replace(/(?<=[A-Za-z][A-Za-z0-9]*)-(?=[A-Za-z0-9])/g, " ")
    .replace(/(?<=[A-Za-z0-9])-(?=[0-9]*[A-Za-z])/g, " ");
}

function readAcronyms(text: string): string {
  return text.replace(/(?<![A-Za-z0-9])[A-Z]{2,3}(?![A-Za-z0-9])/g, (word) => letters(word));
}

/** 한 글자씩인 줄임말(I/O, A/S)은 한 낱말로 읽습니다. 서버 음성은 원문을 그대로 넘깁니다. 나머지 빗금은 띄웁니다. */
function readSlashes(match: string, first?: string, second?: string, keepNames = false): string {
  if (first === undefined || second === undefined) return " ";
  return keepNames ? match : letters(first + second);
}

function cleanSymbols(text: string, keepNames = false): string {
  return text
    .replace(/[~∼]/g, " 에서 ")
    .replace(/(?<=\S)-(?=\S)/g, (hyphen, at: number, whole: string) =>
      keepNames && /[A-Za-z]/.test(whole[at - 1]) && /[A-Za-z]/.test(whole[at + 1]) ? hyphen : " ",
    )
    .replace(/\s-\s/g, " ")
    .replace(
      /(?<![A-Za-z0-9])([A-Za-z])\/([A-Za-z])(?![A-Za-z0-9])|[/|]/g,
      (match, first, second) => readSlashes(match, first, second, keepNames),
    )
    .replace(/·/g, ", ")
    .replace(/\+/g, " 플러스 ")
    .replace(/×/g, " 곱하기 ")
    .replace(/&/g, " 앤 ")
    .replace(/%/g, " 퍼센트")
    .replace(/[#*_`]/g, "");
}

/** M.2 SSD 규격 번호(2280, 22110)는 너비와 길이를 붙여 쓴 것이라 한 자리씩 읽습니다. */
function readFormFactors(text: string): string {
  return text.replace(
    /(M\.2)([\s-]?)(22\d{2,3})(?!\d)/gu,
    (_match, name: string, gap: string, digits: string) =>
      `${name}${gap ? " " : ""}${modelDigits(digits)}`,
  );
}

/** 화면 글 한 문장을 소리 내어 읽을 글로 바꿉니다. 같은 입력에는 늘 같은 글을 돌려줍니다. */
export function toSpoken(
  text: string,
  dictionary: readonly ReadingEntry[] = [],
  options: SpokenOptions = {},
): string {
  const keepNames = options.keepNames === true;
  const entries = sorted(dictionary);
  const units = unitTable(
    dictionary.filter((entry) => entry.unit && entry.text.trim() && entry.spoken.trim()),
  );
  // 조사는 앞말을 어떻게 읽을지 정해진 뒤에 고르므로 자리만 표시해 둡니다.
  let out = text.normalize("NFC").replace(BEFORE_PARTICLE, JOINT);
  out = readNumbersBeforeNames(readFormFactors(out), entries);
  // 사전을 먼저 봐서 "Micro-ATX", "Wi-Fi" 처럼 하이픈이 든 이름을 살립니다.
  out = applyDictionary(out, entries, keepNames);
  out = splitHyphens(out, keepNames);
  out = expandRanges(out, units);
  out = readMonthsAndCounters(out);
  out = readScaledAndUnits(out, units);
  out = readModelTokens(out, entries, keepNames);
  // 숫자와 붙어 있어 처음에 못 본 이름("4060Ti" 의 Ti)을 한 번 더 봅니다.
  out = applyDictionary(out, entries, keepNames);
  out = readPlainNumbers(out, keepNames);
  if (!keepNames) out = readAcronyms(out);
  out = cleanSymbols(out, keepNames);
  return out
    .replace(JOINED_PARTICLE, (_match, before: string, particle: string) => {
      return before + fitParticle(before, particle);
    })
    .replace(/\s+([,.!?])/g, "$1")
    .replace(/\s+/g, " ")
    .trim();
}
