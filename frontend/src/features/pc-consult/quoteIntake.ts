import { CATEGORY_LABELS, CATEGORIES, type Category, type Purpose, type Survey } from "./types";

export type QuoteIntake = Pick<Survey, "budget" | "purposes"> &
  Partial<Pick<Survey, "resolution" | "frameRate">>;

const purposes: [Purpose, RegExp][] = [
  ["gaming", /게임|게이밍|배틀그라운드|배그|발로란트|오버워치|리그\s*오브\s*레전드/],
  ["video", /영상\s*편집|동영상\s*편집|렌더링|프리미어\s*프로/],
  ["image", /사진\s*(?:편집|보정)|이미지\s*편집|그래픽\s*디자인|포토샵/],
  ["other", /사무용?|문서\s*작업|웹\s*서핑|인터넷\s*강의/],
];

const symptoms = /[렉랙]|끊[기겨김]|버벅|느려|느린|느려졌|부족|과열|발열|꺼져/;
const component = /gpu|cpu|그래픽\s*카드|글카|메인보드|모니터|램|메모리|ssd|쿨러|케이스|파워|부품/i;
const componentBudget = new RegExp(
  "(?:" +
    component.source +
    ")\\s*(?:에는?|는|은)?\\s*(?:예산(?:으로|은|는|이)?|가격(?:은|이)?)?\\s*(?:한|약|최대)?\\s*$",
  "i",
);
const request = /(?:맞춰|맞추어|짜|뽑아|구성해|조립해|설계해|추천해|견적.{0,5}내)\s*(?:줘|주|줄)/;

/** 구매 요청의 물음표와 제품·정책에 대한 질문을 구분한다. */
function isSurveyStatement(text: string) {
  if (
    /만약|라면|다면|말고|하지\s*마|말아|비교|배송|환불|반품|견적서\s*(?:조회|확인)|얼마|어때|차이|어떻게/.test(
      text,
    )
  )
    return false;
  return !/[?？]|인가요|나요[.!]?$|까요[.!]?$/.test(text) || request.test(text);
}

const modelPatterns: Partial<Record<keyof Survey["owned"], RegExp>> = {
  gpu: /(?:geforce\s*)?(?:rtx|gtx|rx)\s*[- ]?\d{3,4}(?:\s*(?:ti super|super|ti|xtx|xt))?/i,
  cpu: /(?:라이젠|ryzen)\s*(?:[3579]\s+)?\d{4}[a-z0-9]*|i[3579][- ]?\d{4,5}[a-z]*/i,
};

export function replacementIntake(text: string): boolean {
  if (!isSurveyStatement(text)) return false;
  return (
    /(?:부품\s*교체|업그레이드|업글)(?:\s*상담)?/.test(text) ||
    (symptoms.test(text) &&
      /쓰|사용|보유|있는데|내\s*(?:컴|pc)|컴퓨터|rtx|gtx|라이젠|ryzen|i[3579]-/i.test(text))
  );
}

/** 시작 화면은 견적 명령뿐 아니라 고객이 설명하는 PC 구매 목적도 받는다. */
export function quoteIntake(message: string): QuoteIntake | null {
  const text = message.normalize("NFKC").toLowerCase();
  if (
    !isSurveyStatement(text) ||
    /교체|업글|업그레이드|노트북|완제품|완본체|기존|쓰던|(?:내|제)\s*(?:pc|피시|컴퓨터)|중고|가구/.test(
      text,
    )
  )
    return null;
  const fields = surveyFields(text);
  const desktop = /pc|피시|피씨|컴퓨터|데스크[톱탑]|조립컴|본체/.test(text);
  const build =
    /조립|견적|부품(?:을|들)?\s*(?:추천|골라|구성)|새\s*(?:컴|pc|피[씨시]|본체)|(?:pc|피[씨시]|컴퓨터|본체)(?:를|을|가)?\s*(?:하나\s*)?(?:새로|맞|짜|구성|설계|사고|사려|살|사야|필요)/.test(
      text,
    );
  const use = fields.purposes.length > 0;
  if (
    (build && (desktop || use || /조립|^견적\s*(?:짜|내)/.test(text))) ||
    (use &&
      !component.test(text) &&
      (desktop || fields.budget || /하고\s*싶|하려|할\s*거|할\s*수|용도|게임용|게이밍/.test(text)))
  )
    return fields;
  return null;
}

export function surveyFields(message: string): QuoteIntake {
  const text = message.normalize("NFKC").toLowerCase();
  const amounts = [...text.matchAll(/(?<![\d,.])(\d+(?:,\d{3})*(?:\.\d+)?)\s*(만|천)?\s*원/g)];
  let budget = 0;
  for (const amount of amounts) {
    const [match, digits, unit] = amount;
    const before = text.slice(0, amount.index);
    const after = text.slice(amount.index + match.length);
    if (
      !componentBudget.test(before) &&
      !/^\s*(?:을|를)?\s*(?:더|추가|할인|이상)/.test(after) &&
      (amounts.length === 1 || /(?:전체|총|총액|총합|본체)\s*(?:예산)?[은는이가]?\s*$/.test(before))
    ) {
      const value =
        Number(digits.replaceAll(",", "")) * (unit === "만" ? 10_000 : unit === "천" ? 1_000 : 1);
      if (Number.isSafeInteger(value) && value > 0 && value <= 1_000_000_000) budget = value;
    }
  }
  const draft: QuoteIntake = {
    budget,
    purposes: purposes.filter(([, pattern]) => pattern.test(text)).map(([purpose]) => purpose),
  };
  const resolution = text.match(/\b(fhd|1080p|qhd|1440p|4k|2160p)\b/g);
  if (resolution?.length === 1) {
    const value = resolution[0];
    draft.resolution = /fhd|1080p/.test(value) ? "fhd" : /qhd|1440p/.test(value) ? "qhd" : "4k";
  }
  const frame = text.match(/(?<!\d)(60|144)\s*(?:프레임|fps|hz|헤르츠)/g);
  if (frame?.length === 1) draft.frameRate = frame[0].startsWith("144") ? "144" : "60";
  return draft;
}

/** 직접 입력한 보유 부품은 선택창에서 직접 입력할 때와 같은 미확인 상태로 둔다. */
export function surveyAnswer(text: string, current: Survey): Survey | null {
  if (!isSurveyStatement(text) || /아니|않/.test(text)) return null;
  const fields = surveyFields(text);
  const patch: Partial<Survey> = {};
  if (fields.budget) patch.budget = fields.budget;
  if (fields.purposes.length)
    patch.purposes = [...new Set([...current.purposes, ...fields.purposes])];
  if (fields.frameRate) patch.frameRate = fields.frameRate;
  if (fields.resolution) patch.resolution = fields.resolution;
  if (/큰 작업|대규모 작업/.test(text)) patch.workScale = "large";
  if (/기본 작업/.test(text)) patch.workScale = "basic";
  if (
    current.mode === "new" &&
    (fields.purposes.length ||
      (component.test(text) && /예산|우선|선호|원해/.test(text)) ||
      /성능.{0,5}우선/.test(text)) &&
    !current.problemNote.includes(text)
  )
    patch.problemNote = [current.problemNote, text].filter(Boolean).join(" ").slice(-500);
  if (current.mode === "replacement") {
    const owned =
      /^(?:보유(?:한)?|사용 중인|쓰는)\s*(\S+?)(?:은|는|이|가)?\s+(.{1,150}?)\s*(?:입니다|예요|이에요|이야)?$/.exec(
        text,
      );
    if (owned) {
      const category = CATEGORIES.find((c) =>
        [c, CATEGORY_LABELS[c].toLowerCase()].includes(owned[1]),
      );
      if (category)
        patch.owned = { ...current.owned, [category]: { category, name: owned[2], part: null } };
    }
    const problems: [string, RegExp][] = [
      ["gaming", /게임.*(?:끊|버벅|[렉랙])|(?:[렉랙]|버벅).{0,12}게임/],
      ["storage", /(?:저장|용량).*부족/],
      ["rendering", /렌더링.*(?:오래|느)/],
      ["heat", /발열|과열/],
      ["power", /전원.*(?:꺼|불안정)/],
      ["multitasking", /(?:여러|멀티).*느/],
    ];
    for (const [category, pattern] of Object.entries(modelPatterns) as [Category, RegExp][]) {
      const name = pattern.exec(text)?.[0];
      if (name && !current.owned[category]?.part && !patch.owned?.[category])
        patch.owned = {
          ...current.owned,
          ...patch.owned,
          [category]: { category, name, part: null },
        };
    }
    if (symptoms.test(text))
      patch.problemNote = [current.problemNote, text].filter(Boolean).join(" ").slice(-500);
    const found = problems.filter(([, pattern]) => pattern.test(text)).map(([id]) => id);
    if (found.length) patch.problems = [...new Set([...current.problems, ...found])];
  }
  return Object.keys(patch).length ? { ...current, ...patch } : null;
}
