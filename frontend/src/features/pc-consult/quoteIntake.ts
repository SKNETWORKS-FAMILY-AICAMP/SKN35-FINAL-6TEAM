import type { Purpose, Survey } from "./types";

export type QuoteIntake = Pick<Survey, "budget" | "purposes"> &
  Partial<Pick<Survey, "resolution" | "frameRate">>;

const purposes: [Purpose, RegExp][] = [
  ["gaming", /게임|게이밍/],
  ["video", /영상\s*편집|동영상\s*편집|렌더링|프리미어\s*프로/],
  ["image", /사진\s*(?:편집|보정)|이미지\s*편집|그래픽\s*디자인|포토샵/],
  ["other", /사무용?|문서\s*작업|웹\s*서핑|인터넷\s*강의/],
];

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
