import { CATEGORY_LABELS, CATEGORIES, type Category, type Purpose, type Survey } from "./types";

export type QuoteIntake = Pick<Survey, "budget" | "purposes"> &
  Partial<Pick<Survey, "resolution" | "frameRate">>;

const purposes: [Purpose, RegExp][] = [
  ["gaming", /게임|게이밍|고성능\s*게음|배틀그라운드|배그|발로란트|오버워치|리그\s*오브\s*레전드/],
  ["video", /영상\s*편집|동영상\s*편집|렌더링|프리미어\s*프로/],
  ["image", /사진\s*(?:편집|보정)|이미지\s*편집|그래픽\s*디자인|포토샵/],
  ["other", /사무용?|문서\s*작업|웹\s*서핑|인터넷\s*강의/],
];

const integratedRequest =
  /내장\s*그래픽(?:\s*카드)?(?:만(?:\s*사용)?|으로만|으로\s*(?:사용|구성))|외장\s*(?:그래픽(?:\s*카드)?|GPU)\s*없이/gi;

export function integratedOnly(survey: Survey) {
  return (
    survey.mode === "new" &&
    !!survey.problemNote.match(integratedRequest) &&
    !/내장\s*그래픽.{0,10}(?:싫|말고|않|하지\s*마|하지\s*말|[?？])/.test(survey.problemNote)
  );
}

export function officeOnly(survey: Survey) {
  return survey.mode === "new" && survey.purposes.length === 1 && survey.purposes[0] === "other";
}

export function withIntegrated(survey: Survey, enabled: boolean) {
  const note = survey.problemNote.replace(integratedRequest, "").trim();
  return {
    ...survey,
    problemNote: [note, enabled ? "내장 그래픽만 사용" : ""].filter(Boolean).join("\n"),
  };
}

const symptoms = /[렉랙]|끊[기겨김]|버벅|느려|느린|느려졌|부족|과열|발열|꺼져/;
const component = /gpu|cpu|그래픽\s*카드|글카|메인보드|모니터|램|메모리|ssd|쿨러|케이스|파워|부품/i;
const componentBudget = new RegExp(
  "(?:" +
    component.source +
    ")\\s*(?:에는?|는|은|만)?\\s*(?:예산(?:으로|은|는|이)?|가격(?:은|이)?|한도(?:는|가)?)?\\s*(?:한|약|최대)?\\s*$",
  "i",
);
const request = /(?:맞춰|맞추어|짜|뽑아|구성해|조립해|설계해|추천해|견적.{0,5}내)\s*(?:줘|주|줄)/;

export const hypothetical =
  /만약|라면|다면|으면|이면|(?:올리|내리|늘리|줄이|바꾸|쓰|하|잡|되)면(?!서)|가정(?!용)|어때|어떨|얼마|비교|가능할까/;
// 서버 quote_answers와 같이 만 단위와 뒤의 잔액을 한 금액으로 읽는다.
export const amountPattern =
  /(?<![\d,.\-−])([-−]\s*)?(?:(?<![가-힣])([일이삼사오육칠팔구십백천]{1,12})만(?:\s*([일이삼사오육칠팔구]?천))?\s*원|(\d+(?:,\d{3})*(?:\.\d+)?)\s*(만(?:\s*(\d+)\s*(천)?\s*원|\s*원|(?=$|[\s.,!?]|으로|까지|정도|이하|선|인데|이야|이에요))|천\s*원|원))/g;

function spokenNumber(text: string) {
  let last = 10000,
    digit = 0,
    total = 0;
  for (const ch of text) {
    const number = "일이삼사오육칠팔구".indexOf(ch) + 1;
    if (number) {
      if (digit) return NaN;
      digit = number;
    } else {
      const unit = 10 ** ("십백천".indexOf(ch) + 1);
      if (unit >= last) return NaN;
      last = unit;
      total += (digit || 1) * unit;
      digit = 0;
    }
  }
  return total + digit;
}

export function wonValue(match: RegExpExecArray) {
  const [, negative, spoken, rest, digits, unit, tail, thousand] = match;
  if (negative) return NaN;
  if (spoken) return spokenNumber(spoken) * 10000 + spokenNumber(rest ?? "");
  if (tail && (tail.length > (thousand ? 1 : 4) || digits.includes("."))) return NaN;
  const [whole, fraction = ""] = digits.replaceAll(",", "").split(".");
  const places = unit.startsWith("만") ? 4 : unit.startsWith("천") ? 3 : 0;
  if (/[1-9]/.test(fraction.slice(places))) return NaN;
  return (
    Number(whole + fraction.slice(0, places).padEnd(places, "0")) +
    Number(tail ?? 0) * (thousand ? 1000 : 1)
  );
}

export function confirmedGpuLimit(survey: Survey, allocation: number) {
  if (survey.mode !== "new") return;
  for (const line of survey.problemNote.split("\n")) {
    if (hypothetical.test(line)) continue;
    for (const amount of line.matchAll(amountPattern)) {
      if (
        /(?:gpu|그래픽\s*카드|글카)(?:에는?|은|는|만|으로)?\s*(?:예산|한도|배정액)?[은는이가을를]?\s*(?:최대|약|한)?\s*$/i.test(
          line.slice(0, amount.index),
        ) &&
        wonValue(amount) === allocation
      )
        return allocation;
    }
  }
}

/** 모니터 가격은 본체 견적의 8개 품목에 들어 있지 않다. */
export function needsTowerBudget(text: string) {
  return (
    /모니터(?:\s*까지|도|를|랑|와)?\s*(?:포함|합쳐|같이|함께)|모니터까지\s*(?:해서|총|\d)/.test(
      text,
    ) &&
    !/모니터(?:를)?\s*포함하지(?:는)?\s*(?:마|않)|본체(?:만|에|는)\s*(?:예산)?[은는이가]?\s*(?:\d+|[일이삼사오육칠팔구십백천]+만)/.test(
      text,
    )
  );
}

/** 구매 요청의 물음표와 제품·정책에 대한 질문을 구분한다. */
function isSurveyStatement(text: string) {
  if (
    hypothetical.test(text) ||
    /말고|하지\s*마|말아|배송|환불|반품|견적서\s*(?:조회|확인)|차이|어떻게/.test(text)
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
  // 조립인지 교체인지 불분명한 브랜드 요청은 유형을 확인할 때까지 보존한다.
  if (!build && /인텔|intel|amd|에이엠디/i.test(text)) return null;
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
  const amounts = needsTowerBudget(text) ? [] : [...text.matchAll(amountPattern)];
  let budget = 0;
  for (const amount of amounts) {
    const [match] = amount;
    const before = text.slice(0, amount.index);
    const after = text.slice(amount.index + match.length);
    if (
      !componentBudget.test(before) &&
      !/시세|판매가|가격|구매했|얼마짜리/.test(text) &&
      !/^\s*(?:을|를)?\s*(?:더|추가|할인|이상)/.test(after) &&
      (amounts.length === 1 ||
        /(?:전체|총|총액|총합|본체(?:만|에)?)\s*(?:예산)?[은는이가]?\s*$/.test(before))
    ) {
      const value = wonValue(amount);
      if (Number.isSafeInteger(value) && value > 0 && value <= 1_000_000_000) {
        budget = value;
        if (/본체(?:만|에|는)\s*(?:예산)?[은는이가]?\s*$/.test(before)) break;
      }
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
  const frame = text.match(/(?<!\d)(60|144)\s*(?:프레임|fps)/g);
  if (frame?.length === 1) draft.frameRate = frame[0].startsWith("144") ? "144" : "60";
  // 기존 "144Hz 게임" 표현에만 적용한다. 명시한 FPS나 모니터 사양이 있으면 추론하지 않는다.
  if (!/모니터|화면|주사율|프레임|fps/.test(text) && /(?<!\d)144\s*(?:hz|헤르츠)\s*게임/.test(text))
    draft.frameRate = "144";
  return draft;
}

/** 직접 입력한 보유 부품은 선택창에서 직접 입력할 때와 같은 미확인 상태로 둔다. */
export function surveyAnswer(text: string, current: Survey): Survey | null {
  if (!isSurveyStatement(text) || /아니|않/.test(text)) return null;
  const fields = surveyFields(text);
  const patch: Partial<Survey> = {};
  if (needsTowerBudget(text)) patch.budget = 0;
  else if (fields.budget) patch.budget = fields.budget;
  if (fields.purposes.length)
    patch.purposes = [...new Set([...current.purposes, ...fields.purposes])];
  if (fields.frameRate) patch.frameRate = fields.frameRate;
  if (fields.resolution) patch.resolution = fields.resolution;
  if (/큰 작업|대규모 작업/.test(text)) patch.workScale = "large";
  if (/기본 작업/.test(text)) patch.workScale = "basic";
  if (
    current.mode === "new" &&
    (fields.purposes.length ||
      /인텔|intel|amd|에이엠디/i.test(text) ||
      text.match(integratedRequest) ||
      (component.test(text) && /예산|우선|선호|원해|한도|배정|확정/.test(text)) ||
      /성능.{0,5}우선/.test(text)) &&
    !needsTowerBudget(text) &&
    !current.problemNote.includes(text)
  )
    patch.problemNote = [current.problemNote, text].filter(Boolean).join("\n").slice(-500);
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
