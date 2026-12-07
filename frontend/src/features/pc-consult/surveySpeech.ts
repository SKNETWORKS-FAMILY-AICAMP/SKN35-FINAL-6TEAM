/**
 * 말한 문장에서 설문 값을 읽습니다. 모델을 부르지 않습니다.
 * 묻거나 가정하는 말은 읽지 않고, 알아들은 말 밖에 다른 내용이 남으면 plain 이 false 입니다.
 */
import { QUESTION, agrees, asking, onlyFiller, plainText, refuses } from "./koreanRequest";
import type { Purpose, Survey } from "./types";

export interface Conditions {
  /** "50만 원 더"처럼 더하거나 빼는 말은 change 입니다. */
  budget?: { amount: number } | { change: number };
  purposes?: { add: Purpose[]; drop: Purpose[]; only: boolean };
  resolution?: Survey["resolution"];
  frameRate?: Survey["frameRate"];
  /** 설문에 없는 프레임을 말했으면 그 값. frameRate 에는 가까운 선택지를 넣습니다. */
  heardFrames?: number;
  workScale?: Survey["workScale"];
}

export interface SurveyRequest {
  found: Conditions;
  /** start 바로 시작 · review 확인 화면으로 · edit 다시 고치기 */
  go: "start" | "review" | "edit" | null;
  answer: "yes" | "no" | null;
  plain: boolean;
}

const ONES: Record<string, number> = {
  일: 1,
  이: 2,
  삼: 3,
  사: 4,
  오: 5,
  육: 6,
  륙: 6,
  칠: 7,
  팔: 8,
  구: 9,
};
const TENS: Record<string, number> = { 십: 10, 백: 100, 천: 1_000 };

/** "300만", "2백50만", "이백오십만", "1억 2천만"을 수로 읽습니다. */
export function koreanNumber(text: string): number {
  let total = 0;
  let group = 0;
  let digit: number | null = null;
  for (const [token] of text.matchAll(/\d[\d,]*(?:\.\d+)?|[가-힣]/g)) {
    if (/\d/.test(token)) digit = Number(token.replaceAll(",", ""));
    else if (token in ONES) digit = ONES[token];
    else if (token in TENS) {
      group += (digit ?? 1) * TENS[token];
      digit = null;
    } else if (token === "만" || token === "억") {
      total += (group + (digit ?? 0) || 1) * (token === "만" ? 10_000 : 100_000_000);
      group = 0;
      digit = null;
    }
  }
  return Math.round(total + group + (digit ?? 0));
}

const DIGITS =
  "(?:\\d{1,3}(?:,\\d{3})+|\\d+)(?:\\.\\d+)?(?:[십백천]\\d*)*(?:\\s?억(?:\\s?\\d+[십백천]?\\s?만)?|\\s?만(?!들))?";
// "이백이요"의 뒤쪽 '이'는 수가 아니라 조사입니다. "이만 할게요"처럼 단위 없는 말은 뒤에서 거릅니다.
const WORDS =
  "(?=[일이삼사오육륙칠팔구]*[십백천만억])(?:(?!이(?:요|에|예|고|면|니|라|야|랑|나|상|하|내))[일이삼사오육륙칠팔구십백천만억])+" +
  "(?:\\s(?=[일이삼사오육륙칠팔구십백천]*[만억])[일이삼사오육륙칠팔구십백천만억]+)*";
const NUMBER = `(?<![가-힣a-z\\d.,])(?:${DIGITS}|${WORDS})`;
const AMOUNT = new RegExp(`(?<number>${NUMBER})\\s?(?<won>원(?!하))?`, "g");
/** 단위를 빼고 "300으로", "이백오십이요"라고만 말했을 때 뒤에 올 수 있는 말. */
const BARE =
  /^(?:$|\s(?!\s*(?:번|개|기가|테라|인치|와트|년|월|시|분))|으로|로|이|요|에|정도|쯤|까지|안|선)/;
const PART_BUDGET =
  /(?:그래픽\s*카드|메인보드|메모리|모니터|케이스|쿨러|파워|부품|저장\s*장치|(?<![a-z])(?:cpu|gpu|ram|ssd))\s*(?:에|은|는|예산[은는이가]?)?\s*$/;

function readAmounts(text: string, loose: boolean) {
  return [...text.matchAll(AMOUNT)].flatMap((match) => {
    const { number, won } = match.groups!;
    const end = match.index + match[0].trimEnd().length;
    const after = text.slice(end);
    const words = !/\d/.test(number);
    if (words && ((!won && !/[십백천]/.test(number)) || /^에(?:요|\s*말씀)/.test(after))) return [];
    let value = koreanNumber(number);
    if (!won && !/[만억]\s*$/.test(number)) {
      // 네 자리 수는 그래픽카드나 CPU 이름(4070, 7600)일 때가 많아 예산으로 보지 않습니다.
      if (!loose || !BARE.test(after)) return [];
      if (value >= 30 && value < 1_000) value *= 10_000;
      else if (value < 100_000) return [];
    }
    return value > 0 && value <= 1_000_000_000 ? [{ value, start: match.index, end }] : [];
  });
}

const RESOLUTIONS: [Survey["resolution"], string][] = [
  ["fhd", "fhd|full\\s?hd|풀\\s?(?:hd|에이치디)|에프\\s?에이치\\s?디|1080p?"],
  ["qhd", "qhd|큐\\s?(?:hd|에이치\\s?디)|1440p?"],
  ["4k", "4k|uhd|유\\s?에이치\\s?디|[포사]\\s?케이|2160p?"],
];
const RESOLUTION = RESOLUTIONS.map(
  ([, words]) => `(?<![a-z\\d가-힣])(?:${words})(?![a-z\\d])`,
).join("|");
const FRAME_UNIT = "(?:프레임|fps|hz|헤르츠|에프피에스)";
const FRAMES = "(?:60|75|100|120|144|165|180|240)";
const NOT_FRAMES = `(?!\\d|[.,]\\d|\\s?(?:[만억원천a-z]|번|개|기가|테라|와트))`;
const framePatterns = (loose: boolean) => [
  `${NUMBER}(?=\\s?${FRAME_UNIT})`,
  `(?<=${FRAME_UNIT}(?:은|는|을|를|도)?\\s?)${FRAMES}${NOT_FRAMES}`,
  // "QHD에 144로"처럼 해상도에 붙여 말하면 프레임입니다.
  `(?<=(?:${RESOLUTION})(?:\\s?해상도)?(?:에서|에|로|랑|하고)?\\s?)${FRAMES}${NOT_FRAMES}`,
  // 설문을 보는 중에 단위 없이 말한 60, 144, 165. 120 이나 180 은 예산일 때가 많습니다.
  ...(loose ? [`(?<![\\d.,]|예산[은는을이]?\\s?)(?:60|144|165)${NOT_FRAMES}`] : []),
];

const PURPOSES: [Purpose, string][] = [
  [
    "gaming",
    "게임|게이밍|배그|배틀\\s*그라운드|오버워치|발로란트|로스트\\s*아크|스팀|(?<![가-힣])롤(?=용|을|이랑|하고|이요|이에요|\\s|$)",
  ],
  [
    "video",
    "(?:동?영상|비디오)\\s*(?:편집|작업|제작)|프리미어(?:\\s*프로)?|다빈치|에프터\\s*이펙트|렌더링",
  ],
  [
    "image",
    "(?:이미지|사진)\\s*(?:편집|보정|작업)|포토샵|라이트룸|일러스트(?:레이터)?|(?:그래픽\\s*)?디자인(?:\\s*작업)?",
  ],
  ["other", "사무|문서\\s*작업|웹\\s*서핑|인터넷\\s*강의|인강|엑셀|일상(?=용|적)"],
];
const DROP =
  /^(?:용(?:도)?)?(?:은|는|을|를|이|가|도)?\s*(?:말고|빼고|빼|제외(?:하고)?|안\s*(?:해|하|할)[가-힣]*)/;
const SCALES: [Survey["workScale"], RegExp][] = [
  ["large", /대규모|대용량|큰\s*(?:파일|작업|프로젝트)/],
  ["basic", /기본\s*(?:작업|규모)|(?:가벼운|간단한)\s*(?:작업|편집)/],
];

/**
 * 설문 칸에 넣을 값을 읽고, 읽은 자리를 뺀 나머지 글을 돌려줍니다.
 * loose 는 설문을 보는 중이라는 뜻입니다. "300으로", "144로"처럼 단위를 빼고 말해도 읽습니다.
 */
export function readConditions(
  message: string,
  loose = false,
): { found: Conditions; rest: string } {
  let rest = plainText(message);
  const found: Conditions = {};
  const cut = (start: number, end: number) => {
    rest = `${rest.slice(0, start)} ${rest.slice(end)}`;
  };

  const frames = new Set<number>();
  for (const pattern of framePatterns(loose)) {
    for (let match; (match = new RegExp(pattern).exec(rest));) {
      frames.add(koreanNumber(match[0]));
      const unit = new RegExp(`^\\s?${FRAME_UNIT}`).exec(rest.slice(match.index + match[0].length));
      cut(match.index, match.index + match[0].length + (unit?.[0].length ?? 0));
    }
  }
  if (frames.size === 1) {
    const [heard] = frames;
    found.frameRate = heard <= 75 ? "60" : "144";
    if (String(heard) !== found.frameRate) found.heardFrames = heard;
  }

  const resolutions = RESOLUTIONS.filter(([, words]) =>
    new RegExp(`(?<![a-z\\d가-힣])(?:${words})(?![a-z\\d])`).test(rest),
  );
  rest = rest.replace(new RegExp(RESOLUTION, "g"), " ");
  if (resolutions.length === 1) found.resolution = resolutions[0][0];

  // "그래픽카드에 80만 원"은 전체 예산이 아니라 부품 조건입니다.
  const amounts = readAmounts(rest, loose).filter(
    (amount) => !PART_BUDGET.test(rest.slice(0, amount.start)),
  );
  const last = amounts.at(-1);
  // "200에서 250만 원 사이"는 큰 값을 예산으로 봅니다. 따로 말한 두 금액은 어느 쪽인지 알 수 없습니다.
  const ranged = amounts
    .slice(1)
    .every((amount, index) =>
      /^\s*(?:에서|부터)?\s*$/.test(rest.slice(amounts[index].end, amount.start)),
    );
  if (last && ranged) {
    const after = rest.slice(last.end);
    const value = Math.max(...amounts.map((amount) => amount.value));
    const change =
      /^(?:\s?(?:정도|쯤))?(?:을|를|만)?\s*(?:더(?![가-힣])|추가|올려|올릴|늘려|늘릴|높여)/.test(
        after,
      )
        ? value
        : /^(?:\s?(?:정도|쯤))?(?:을|를|만)?\s*(?:덜|줄여|줄일|낮춰|낮출|내려|깎|빼)/.test(after)
          ? -value
          : 0;
    if (!/^\s*(?:을|를)?\s*(?:이상|할인|짜리|차이|씩|초과)/.test(after)) {
      found.budget = change ? { change } : { amount: value };
      cut(amounts[0].start, last.end);
    }
  }

  const add: Purpose[] = [];
  const drop: Purpose[] = [];
  for (const [purpose, words] of PURPOSES) {
    for (let match; (match = new RegExp(words).exec(rest));) {
      const end = match.index + match[0].length;
      const dropped = DROP.exec(rest.slice(end));
      const list = dropped ? drop : add;
      if (!list.includes(purpose)) list.push(purpose);
      cut(match.index, end + (dropped?.[0].length ?? 0));
    }
  }
  if (add.length || drop.length)
    found.purposes = {
      add: add.filter((purpose) => !drop.includes(purpose)),
      drop,
      only:
        add.length > 0 &&
        /(?:용도|목적)(?:는|은|를|을)\s|바꿔|바꾸|바꿀|변경/.test(rest) &&
        !/(?:^|\s)도(?:\s|$)|추가|함께|같이/.test(rest),
    };

  for (const [scale, pattern] of SCALES) {
    if (found.workScale || !pattern.test(rest)) continue;
    found.workScale = scale;
    rest = rest.replace(pattern, " ");
  }
  return { found, rest };
}

const COMMANDS: [NonNullable<SurveyRequest["go"]>, RegExp][] = [
  [
    "start",
    new RegExp(
      [
        "(?:상담|설계|견적)?(?:을|를)?\\s*(?:시작|진행|출발|시도)(?:이요|요|해요?|합시다|\\s*부탁[가-힣]*)?(?=\\s*$)",
        `(?:상담|설계|견적)?(?:을|를)?\\s*${asking("시작하|진행하|시도하", "시작해|진행해|시도해", "시작할|진행할|시도할")}`,
        `(?:견적|부품|조립)(?:을|를|도)?\\s*(?:좀\\s*)?${asking("짜|내|뽑|맞추|고르", "짜|내|뽑아|맞춰|골라", "짤|낼|뽑을|맞출|고를")}`,
        `(?:이대로|그대로|이제)\\s*${asking("가", "가", "갈")}`,
      ].join("|"),
      "g",
    ),
  ],
  [
    "review",
    new RegExp(
      [
        "다음(?:\\s*단계)?(?:으로|로)?(?:\\s*(?:넘어)?가[가-힣]*)?(?:\\s*(?:줘|주세요|볼게요?))?요?(?=\\s*$)",
        "확인(?:해\\s*(?:줘|주세요|볼게요?)|할게요?|했어요?|이요|요)?(?=\\s*$)",
        "다\\s*(?:했|됐|적었|말했|골랐)[가-힣]*|(?<![가-힣])됐(?:어요?|습니다)(?=\\s*$)",
        "(?:그게|이게|그거면|이거면)\\s*(?:다|전부|끝)[가-힣]*",
        "(?:기본값?|그대로|이대로)(?:으로|로)?\\s*(?:둘게요?|할게요?|해\\s*(?:줘|주세요)|하자|좋아요?)",
      ].join("|"),
      "g",
    ),
  ],
  [
    "edit",
    new RegExp(
      [
        asking("고치|수정하|바꾸", "고쳐|수정해|바꿔", "고칠|수정할|바꿀"),
        `다시\\s*${asking("쓰|적|하|정하|입력하", "써|적어|해|정해|입력해", "쓸|적을|할|정할|입력할")}`,
        "(?:고칠|수정할|바꿀)\\s*(?:게|거|것|부분|내용)(?:이|가)?\\s*(?:있|생겼)[가-힣]*",
        `(?:이전|뒤|설문)(?:으로|로)(?:\\s*(?:돌아)?(?:${asking("가", "가", "갈")}|가(?:요|기)?(?![가-힣])))?`,
      ].join("|"),
      "g",
    ),
  ],
];
const FILLER = new RegExp(
  `^(?:${[
    "네|넵|예|응|어|음|아|자|그래요?|그렇게|그럼|그러면|좋아요?|맞아요?|오케이|그리고|근데|그런데|아니(?:요|면)?|그냥|일단|우선|혹시|좀|조금|한|약|대략|총|전체|최대|딱|이제|바로|빨리|다시",
    "두고|놔두고|됐어요?|본체|컴퓨터|피씨|피시|pc|새|모니터|화면|해상도|주사율|프레임|예산|금액|용도|목적|규모|작업|성능|목표|설문|조건|값|칸|상담|이대로|그대로|기본값?(?:으로|로)?|나머지(?:는)?",
    "(?:예산|금액|용도|목적|해상도|프레임|주사율|모니터|화면|규모|작업)(?:은|는|이|가|을|를|도)",
    "(?:용(?:도)?)?(?:으로요?|로요?|은|는|이|가|을|를|도|만요?|에|에서|랑|이랑|하고|와|과|까지)",
    "안에서|안으로|안쪽(?:으로)?|이내(?:로)?|이하(?:로)?|정도(?:로|는|요|예요|면)?|쯤(?:으로|요)?|선에서|사이(?:로|에서|요)?|둘|다요?|더|추가로?|주로|위주(?:로|예요)?|많이|자주|가끔|같이|함께",
    "전?용(?:도)?(?:이에요|예요|이야|이요|요|이고)?|이요|요|이에요|예요|이야|야|이고|고|입니다|이거든요?|거든요?|이면|면",
    "(?:할|쓸|돌릴|볼|될)|수|것|(?:거|건)(?:야|예요|에요|라서?|데요?|고요?)|같아요?|같습니다|까지는|괜찮아요?|괜찮습니다|(?:하|쓰|돌리)려고(?:요|해요?|합니다)?|해요?|해서|맞춰서?|합니다|하고|하면|하는|써요?|씁니다|생각(?:해요?|하고|이에요|중이에요|합니다)|있어요?|있습니다|원해요|싶어요?|(?:이|으)?면|좋겠[가-힣]*|줘|주세요",
  ].join("|")})$`,
);
const SETTING = new RegExp(
  asking(
    "바꾸|맞추|하|적|넣|쓰|잡|정하|설정하|변경하|올리|늘리|높이|줄이|낮추|내리|추가하|빼|돌리",
    "바꿔|맞춰|해|적어|넣어|써|잡아|정해|설정해|변경해|올려|늘려|높여|줄여|낮춰|내려|추가해|빼|돌려",
    "바꿀|맞출|할|적을|넣을|쓸|잡을|정할|설정할|변경할|올릴|늘릴|높일|줄일|낮출|내릴|추가할|뺄|돌릴",
  ),
  "g",
);

/** 설문을 보는 중에 한 말. 값도 부탁도 없으면 null 이고, 그 말은 상담 직원에게 갑니다. */
export function surveySpeech(message: string): SurveyRequest | null {
  const text = plainText(message);
  if (agrees(text)) return { found: {}, go: null, answer: "yes", plain: true };
  if (refuses(text)) return { found: {}, go: null, answer: "no", plain: true };
  if (QUESTION.test(text)) return null;
  const { found, rest } = readConditions(message, true);
  const heard = Object.keys(found).length > 0;
  const clear = (left: string) => onlyFiller(left.replace(SETTING, " "), FILLER);
  // 값을 말하면서 "바꿔 줘"라고 한 것은 값만 바꾸면 되는 말입니다.
  const go = COMMANDS.find(
    ([name, pattern]) =>
      !(heard && name === "edit") && rest.search(pattern) >= 0 && clear(rest.replace(pattern, " ")),
  );
  if (!heard && !go) return null;
  return { found, go: go?.[0] ?? null, answer: null, plain: Boolean(go) || clear(rest) };
}

export function applyConditions(survey: Survey, found: Conditions): Survey {
  const { budget, purposes, resolution, frameRate, workScale } = found;
  const next = { ...survey };
  if (budget)
    next.budget = Math.max(0, "amount" in budget ? budget.amount : survey.budget + budget.change);
  if (purposes) {
    const kept = purposes.only ? [] : survey.purposes;
    next.purposes = [...new Set([...kept, ...purposes.add])].filter(
      (purpose) => !purposes.drop.includes(purpose),
    );
  }
  if (resolution) next.resolution = resolution;
  if (frameRate) next.frameRate = frameRate;
  if (workScale) next.workScale = workScale;
  return next;
}
