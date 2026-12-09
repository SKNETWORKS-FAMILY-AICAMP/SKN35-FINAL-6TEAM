import { CATEGORY_LABELS, CATEGORIES, type Category, type Purpose, type Survey } from "./types";

export type QuoteIntake = Pick<Survey, "budget" | "purposes"> &
  Partial<Pick<Survey, "resolution" | "frameRate">>;

const purposes: [Purpose, RegExp][] = [
  ["gaming", /게임|게이밍/],
  ["video", /영상\s*편집|동영상\s*편집|렌더링|프리미어\s*프로/],
  ["image", /사진\s*(?:편집|보정)|이미지\s*편집|그래픽\s*디자인|포토샵/],
  ["other", /사무용?|문서\s*작업|웹\s*서핑|인터넷\s*강의/],
];

const symptoms = /[렉랙]|끊[기겨김]|버벅|느려|느린|느려졌|부족|과열|발열|꺼져/;
const modelPatterns: Partial<Record<keyof Survey["owned"], RegExp>> = {
  gpu: /(?:geforce\s*)?(?:rtx|gtx|rx)\s*[- ]?\d{3,4}(?:\s*(?:ti super|super|ti|xtx|xt))?/i,
  cpu: /(?:라이젠|ryzen)\s*(?:[3579]\s+)?\d{4}[a-z0-9]*|i[3579][- ]?\d{4,5}[a-z]*/i,
};

export function replacementIntake(text: string): boolean {
  if (/만약|라면|다면|하지\s*마|말고|비교|[?？]/.test(text)) return false;
  return (
    /(?:부품\s*교체|업그레이드|업글)(?:\s*상담)?/.test(text) ||
    (symptoms.test(text) &&
      /쓰|사용|보유|있는데|내\s*(?:컴|pc)|컴퓨터|rtx|gtx|라이젠|ryzen|i[3579]-/i.test(text))
  );
}

/** Prefill supported fields only when the customer asks to build a new desktop. */
export function quoteIntake(message: string): QuoteIntake | null {
  const text = message.normalize("NFKC").toLowerCase();
  if (!/pc|피시|피씨|컴퓨터|데스크[톱탑]|조립컴|본체/.test(text)) return null;
  if (
    /교체|업글|업그레이드|노트북|완제품|완본체|기존|쓰던|(?:내|제)\s*(?:pc|피시|컴퓨터)|중고|만약|라면|다면|비교|하지\s*마|말아|말고|견적서\s*(?:조회|확인)/.test(
      text,
    )
  )
    return null;
  if (
    !/견적|조립|(?:pc|피시|피씨|컴퓨터|데스크[톱탑]|본체)(?:를|을|하나)?\s*(?:맞|짜|구성|설계)/.test(
      text,
    )
  )
    return null;
  if (
    !/(?:맞춰|맞추어|짜|뽑아|구성해|조립해|설계해|견적.{0,5}내)\s*(?:줘|주)|(?:맞추|조립하)고\s*싶|견적(?:을|도)?\s*(?:부탁|요청|원해|원합니다)/.test(
      text,
    )
  )
    return null;

  return surveyFields(text);
}

export function surveyFields(message: string): QuoteIntake {
  const text = message.normalize("NFKC").toLowerCase();
  const amounts = [...text.matchAll(/(?<![\d,.])([\d,]+(?:\.\d+)?)\s*(만|천)?\s*원/g)];
  let budget = 0;
  if (amounts.length === 1) {
    const [match, digits, unit] = amounts[0];
    const before = text.slice(0, amounts[0].index);
    const after = text.slice(amounts[0].index + match.length);
    if (
      !/(?:gpu|cpu|그래픽\s*카드|메인보드|모니터|부품)\s*(?:에|는|은|예산[은는이가]?)?\s*$/.test(
        before,
      ) &&
      !/^\s*(?:을|를)?\s*(?:더|추가|할인|이상)/.test(after)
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
  const resolution = text.match(/\b(fhd|qhd|4k)\b/g);
  if (resolution?.length === 1) draft.resolution = resolution[0] as Survey["resolution"];
  const frame = text.match(/(?<!\d)(60|144)\s*(?:프레임|fps|hz|헤르츠)/g);
  if (frame?.length === 1) draft.frameRate = frame[0].startsWith("144") ? "144" : "60";
  return draft;
}

/** 직접 입력한 보유 부품은 선택창에서 직접 입력할 때와 같은 미확인 상태로 둔다. */
export function surveyAnswer(text: string, current: Survey): Survey | null {
  if (/[?？]|얼마|어때|가능|만약|라면|아니|말고|않|비교|인가요|나요$|까요$/.test(text)) return null;
  const fields = surveyFields(text);
  const patch: Partial<Survey> = {};
  if (fields.budget) patch.budget = fields.budget;
  if (fields.purposes.length) patch.purposes = fields.purposes;
  if (fields.frameRate) patch.frameRate = fields.frameRate;
  if (fields.resolution) patch.resolution = fields.resolution;
  if (/큰 작업|대규모 작업/.test(text)) patch.workScale = "large";
  if (/기본 작업/.test(text)) patch.workScale = "basic";
  if (current.mode === "new" && fields.purposes.length && !current.problemNote.includes(text))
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
