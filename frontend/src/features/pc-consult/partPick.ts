/** 부품을 고르는 화면에서 한 말을 읽습니다. 모델을 부르지 않고, 문장 전체가 맞을 때만 알아듣습니다. */
import { QUESTION, agrees, asking, onlyFiller, plainText, refuses } from "./koreanRequest";
import { partMentions } from "./partRevisit";
import type { Candidate, CandidateResult, Category } from "./types";

export interface PartPick {
  kind:
    | "recommended" // 추천으로 할게
    | "rest" // 남은 건 추천대로
    | "number" // 3번(카드 번호)
    | "nth" // 두 번째(방금 들은 순서)
    | "that" // 그걸로 · 담아 줘
    | "cheapest" // 제일 싼 걸로
    | "keep" // 그대로 둘게 · 이대로 할게
    | "named" // 라이젠 7 8700F로
    | "suggest" // 추천해 줘
    | "others" // 다른 거 보여 줘
    | "yes"
    | "no"
    | "back"
    | "again" // 다시 찾아 줘
    | "approve" // 이대로 확정할게
    | "stop";
  /** number 와 nth 의 순서. 1부터 세고 "마지막"은 -1 입니다. */
  order?: number;
  /** 함께 말한 제품 이름 조각. 한글로 말한 것도 영문으로 바꿔 둡니다. */
  names: string[];
  category: Category | null;
  /** "3번"처럼 담겠다는 말 없이 가리키기만 했으면 false. 화면이 방금 물었을 때만 담습니다. */
  taking: boolean;
}

// 부품 이름은 영문으로 등록돼 있는데 받아쓰기는 한글로 적을 때가 많습니다.
const ALIASES = new Map(
  (
    "인텔 intel 에이엠디 amd 암드 amd 라이젠 ryzen 코어 core 지포스 geforce 엔비디아 geforce nvidia geforce 라데온 radeon " +
    "알티엑스 rtx 에이수스 asus 아수스 asus 엠에스아이 msi 기가바이트 gigabyte 애즈락 asrock 조텍 zotac 피앤와이 pny " +
    "사파이어 sapphire 파워컬러 powercolor 삼성 samsung 크루셜 crucial 킹스톤 kingston 커세어 corsair 지스킬 skill " +
    "팀그룹 teamgroup 패트리어트 patriot 녹투아 noctua 써멀라이트 thermalright 써멀테이크 thermaltake 딥쿨 deepcool " +
    "리안리 lian 프랙탈 fractal 몬텍 montech 시소닉 seasonic 토마호크 tomahawk 박격포 mortar 터프 tuf 스트릭스 strix " +
    "벤투스 ventus 윈드포스 windforce 챌린저 challenger 게이밍 gaming 메쉬 mesh 화이트 white 흰색 white 블랙 black " +
    "검은색 black 검정 black 기가 gb 와트 w"
  )
    .split(" ")
    .flatMap((word, index, words) => (index % 2 ? [] : [[word, words[index + 1]] as const])),
);
const NAME = new RegExp(`[a-z0-9]+|${[...ALIASES.keys()].join("|")}`, "g");

const THING = "(?:제품|부품|모델|후보|상품|카드|걸|거|것|꺼)?";
const BY = "(?:(?:으로|로)요?|이요|요|을|를|은|는|이|가)?";
const TOP = "(?:제일|가장|젤)";
const REST =
  "(?:남은|나머지|뒤에|앞으로)\\s*(?:부품|건|거|것)?(?:들)?(?:은|는|도)?|전부|모두|싹|끝까지|(?<![가-힣])다(?![가-힣])";
const RECOMMENDED =
  "(?:ai\\s*)?추천(?:하는|한|해\\s*(?:준|주신)|받은)?\\s*" +
  "(?:(?:제품|부품|모델|후보|상품|걸|거|것)?(?:으로|로|대로|\\s*그대로)요?|(?:제품|부품|모델|후보|상품)(?:을|를)?)|알아서";
const NUMBER = `(?<number>\\d{1,2}|[일삼사오육칠팔구십])\\s?번(?!째)\\s*${THING}${BY}`;
const NTH =
  "(?:(?<nth>첫|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|\\d{1,2})\\s?번째|(?<word>첫째|둘째|셋째|넷째)|" +
  `(?<top>맨\\s*(?:위|앞)(?:에)?(?:\\s*있는)?)|(?<last>마지막))\\s*${THING}${BY}`;
const THAT = `(?:그|이|저)\\s?(?:걸|거|것|제품|부품|모델|상품)${BY}|(?:방금|아까)?\\s*(?:말한|말씀하신|추천한|보여\\s*준)\\s*(?:걸|거|것|제품)${BY}`;
const CHEAPEST = `${TOP}\\s*(?:싼|저렴한|값싼)\\s*${THING}${BY}|최저가\\s*${THING}${BY}`;
const KEEP =
  `(?:그대로|이대로|원래대로|(?:원래|기존|아까|전에)\\s*(?:고른|선택한|담은)?\\s*(?:걸|거|것|제품)${BY})` +
  `\\s*(?:${asking("두|놔두|유지하", "둬|놔둬|유지해", "둘|놔둘|유지할")})?|안\\s*바꿀(?:래|게)요?`;

const SHOW =
  "(?:보여|추천해|알려|말해)\\s*(?:줘|주세요|줄래|주실래)[가-힣]*|(?:볼래|볼게|보고\\s*싶)[가-힣]*";
const SUGGEST =
  `추천\\s*(?:제품|부품|모델|후보)?(?:은|는|이|을|를|도)?\\s*(?:좀\\s*)?(?:${SHOW}|해\\s*(?:줘|주세요|줄래|주실래)[가-힣]*|부탁[가-힣]*|뭐[가-힣]*|있[가-힣]*)|` +
  "(?:뭐|뭘|어떤\\s*(?:걸|거))\\s*추천[가-힣]*(?:\\s*(?:줘|주세요|줄래)[가-힣]*)?|추천\\s*좀|추천(?:은|이요|요)?(?=\\s*$)";
const OTHERS = `(?:다른|딴)\\s*(?:제품|모델|후보|상품|걸|거|것|건|게)?(?:으로|로|은|도|을|를)?\\s*(?:좀\\s*)?(?:${SHOW}|(?:뭐\\s*)?(?:없|있)(?:어|나|을까)요?|뭐(?:야|예요)?|${asking("하", "해", "할")})?(?=\\s*$)`;
const BACK = `(?:이전|뒤|앞)\\s*(?:단계|부품|화면)?(?:으로|로)\\s*(?:${asking("돌아가|가|넘어가", "돌아가|가|넘어가", "돌아갈|갈|넘어갈")}|(?:돌아)?가요?(?=\\s*$))?`;
const AGAIN = `(?:다시|한\\s*번\\s*더)\\s*(?:한\\s*번\\s*)?(?:${asking("찾|시도하|불러오|만들", "찾아|시도해|불러와?|만들어", "찾을|시도할|불러올|만들")}|시도)|재시도(?:해\\s*(?:줘|주세요))?`;
const APPROVE = `(?:(?:이|그)\\s?(?:대로|걸로|거로|구성으로)|견적(?:을|서를|으로)?)?\\s*(?:승인|확정|결제|구매|주문|진행)(?:을|를)?\\s*(?:${asking("하", "해", "할")}|해요?|합시다|합니다|이요|요)?`;
const STOP =
  /^(?:(?:아니|야|이제|잠깐만?)\s*)?(?:그만(?:요|\s*(?:해|하|담|골|둬|멈)[가-힣]*(?:\s*(?:줘|주세요))?)?|멈춰[가-힣]*(?:\s*(?:줘|주세요))?|스톱|중지(?:해\s*(?:줘|주세요))?|잠깐만?요?|잠시만요?)$/;

const TAKE = new RegExp(
  [
    asking(
      "담|고르|선택하|하|정하|가|넣|사|추가하",
      "담아|골라|선택해|해|정해|가|넣어|사|추가해",
      "담을|고를|선택할|할|정할|갈|넣을|살|추가할",
    ),
    "(?:담아|골라|선택해|정해|해|넣어)(?:요|라)?(?=\\s*$)",
    "(?:선택|결정|추가)(?:이요|요)?(?=\\s*$)|(?:부탁|좋겠)[가-힣]*|(?<![가-힣])(?:줘|주세요)(?=\\s*$)",
  ].join("|"),
  "g",
);
const FILLER = new RegExp(
  `^(?:${[
    "네|넵|예|응|어|음|아|자|그래요?|그럼|그러면|좋아요?|좋네요?|오케이|아니(?:요)?|그냥|일단|우선|이제|바로|좀|저는?|나는?|난|전|저희는?|다음(?:은|도)?",
    "부품|제품|모델|후보|상품|카드|번호|구성|시리즈|색(?:상)?|(?:걸|거|것|꺼|건|짜리)(?:으로|로|은|도|을)?요?",
    "(?:(?:으로|로)요?|을|를|은|는|이|가|도|만)|이요|요|이에요|예요|이야|야|입니다",
  ].join("|")})$`,
);

const KINDS: [PartPick["kind"], string][] = [
  ["again", AGAIN],
  ["approve", APPROVE],
  ["suggest", SUGGEST],
  ["others", OTHERS],
  ["back", BACK],
  ["recommended", RECOMMENDED],
  ["cheapest", CHEAPEST],
  ["keep", KEEP],
  ["number", NUMBER],
  ["nth", NTH],
  ["that", THAT],
];
const ASKED = new Set<PartPick["kind"]>(["suggest", "others"]);
const WORDS: Record<string, number> = {
  첫: 1,
  한: 1,
  두: 2,
  세: 3,
  네: 4,
  다섯: 5,
  여섯: 6,
  일곱: 7,
  여덟: 8,
  아홉: 9,
  열: 10,
  첫째: 1,
  둘째: 2,
  셋째: 3,
  넷째: 4,
};
const DIGITS = "일이삼사오육칠팔구십";

/** 고르는 말이 아니거나 묻는 말이면 null 이고, 그 말은 상담 직원에게 갑니다. */
export function partPick(message: string): PartPick | null {
  // "3번 말고 5번으로"는 뒤에 말한 것이 고르는 말입니다.
  const text = plainText(message).replace(/^.*말고\s*/, "");
  const simple = (kind: PartPick["kind"]): PartPick => ({
    kind,
    names: [],
    category: null,
    taking: true,
  });
  if (agrees(text)) return simple("yes");
  if (refuses(text)) return simple("no");
  if (STOP.test(text)) return simple("stop");

  const { categories, rest } = partMentions(text);
  if (categories.length > 1) return null;
  const [category = null] = categories;
  for (const [kind, words] of KINDS) {
    const match = new RegExp(words).exec(rest);
    if (!match || (!ASKED.has(kind) && QUESTION.test(text))) continue;
    let left = `${rest.slice(0, match.index)} ${rest.slice(match.index + match[0].length)}`;
    const everything = kind === "recommended" && new RegExp(REST).test(left);
    if (everything) left = left.replace(new RegExp(REST, "g"), " ");
    const { names, left: others } = takeNames(left);
    const bare = others.replace(TAKE, " ");
    if (!onlyFiller(bare, FILLER)) continue;
    const { number, nth, word, top, last } = match.groups ?? {};
    const spoken = number ?? nth ?? word;
    return {
      kind: everything ? "rest" : kind,
      ...(spoken && { order: Number(spoken) || WORDS[spoken] || DIGITS.indexOf(spoken) + 1 }),
      ...(top && { order: 1 }),
      ...(last && { order: -1 }),
      names,
      category,
      taking: bare !== others || /(?:으로|로|대로|이요|요)$/.test(match[0].trim()),
    };
  }
  // "인텔이 좋아요?"는 물음표가 빠지면 부탁처럼 보입니다.
  if (QUESTION.test(text) || /[이가]\s*좋|낫|나은|나아/.test(text)) return null;
  const { names, left } = takeNames(rest);
  const bare = left.replace(TAKE, " ");
  if (!onlyFiller(bare, FILLER)) return null;
  // "그럼 담아 줘"는 방금 이야기한 제품을 담으라는 말입니다.
  if (!names.length) return bare === left ? null : { ...simple("that"), category };
  return {
    kind: "named",
    names,
    category,
    taking: bare !== left || /(?:으로|로)요?(?:\s|$)|(?:이요|요)$/.test(left),
  };
}

/** 문장에서 제품 이름 조각만 떼어 냅니다. 부품 이름은 partMentions 가 이미 뺐습니다. */
function takeNames(text: string) {
  const names: string[] = [];
  const left = text
    .replace(/(\d+)\s*테라(?:바이트)?/g, (_, count: string) => `${count}000 기가`)
    .replace(NAME, (word) => {
      names.push(ALIASES.get(word) ?? word);
      return " ";
    });
  return { names, left };
}

/** 화면 카드의 번호와 말로 부르는 번호가 같도록 둘 다 이 목록을 씁니다. 케이스 팬은 쿨러와 따로 고릅니다. */
export const pickList = (result: CandidateResult) =>
  result.passed.filter(({ part }) => part.specs.cooling_type !== "case_fan");

/** 이름 조각이 모두 들어 있는 후보. "14600K"는 14600KF 보다 글자가 똑같은 14600K 를 앞세웁니다. */
export function namedParts(list: readonly Candidate[], names: readonly string[]): Candidate[] {
  const scored = list.map((candidate) => {
    const words = candidate.part.name.toLowerCase().split(/[^a-z0-9]+/);
    const joined = words.join("");
    const score = Math.min(
      ...names.map((name) =>
        words.includes(name) ? 2 : name.length >= 3 && joined.includes(name) ? 1 : 0,
      ),
    );
    return { candidate, score };
  });
  const best = Math.max(0, ...scored.map(({ score }) => score));
  return best ? scored.filter(({ score }) => score === best).map(({ candidate }) => candidate) : [];
}

const squash = (text: string) => text.toLowerCase().replace(/[^a-z0-9가-힣]+/g, "");

/** 상담 답에 이름이 나온 후보를 말한 순서대로. 긴 이름부터 지워 가며 찾아 이름이 겹치는 제품을 잘못 짚지 않습니다. */
export function partsNamedIn(answer: string, list: readonly Candidate[]): Candidate[] {
  const spellings = list.flatMap((candidate) => {
    const { name, brand } = candidate.part;
    const base = name.split(" · ")[0];
    // "i5-14600K"는 "14600K"라고만 부를 때가 많습니다.
    const model = base.split(/[\s-]+/).filter((word) => /\d/.test(word));
    const unbranded = brand && base.startsWith(brand) ? base.slice(brand.length) : base;
    return [name, base, unbranded, ...model]
      .map(squash)
      .filter((spelling) => spelling.length >= 5)
      .map((spelling) => ({ spelling, candidate }));
  });
  const found = new Map<Candidate, number>();
  let left = squash(answer);
  for (const { spelling } of spellings.toSorted((a, b) => b.spelling.length - a.spelling.length)) {
    const at = left.indexOf(spelling);
    if (at < 0) continue;
    for (const entry of spellings)
      if (entry.spelling === spelling && !found.has(entry.candidate))
        found.set(entry.candidate, at);
    left = left.replaceAll(spelling, " ".repeat(spelling.length));
  }
  return [...found].toSorted(([, a], [, b]) => a - b).map(([candidate]) => candidate);
}

/** 상담 답이 "1. …, 2. …"처럼 따로 번호를 매겼으면 그 번호의 줄. 번호가 없는 답이면 undefined 입니다. */
export function numberedLine(answer: string, order: number): string | undefined {
  const lines = [...answer.matchAll(/^\s*(?:[-*·]\s*)?(\d{1,2})\s*(?:[.)]|번)\s*(.+)$/gm)];
  if (!lines.length) return undefined;
  const line = order === -1 ? lines.at(-1) : lines.find(([, number]) => Number(number) === order);
  return line?.[2] ?? "";
}
