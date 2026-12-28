import type { CandidateResult, Survey } from "./types";
import { amountPattern, hypothetical, needsTowerBudget, wonValue } from "./quoteIntake";

export interface DesignRevision {
  budget?: number;
  resolution?: Survey["resolution"];
  cpuBrand?: "Intel" | "AMD";
}

/** 단위를 생략한 금액은 현재 구성에 적용하기 전에 원 단위로 다시 확인한다. */
export function spokenGpuBudget(text: string) {
  const match =
    /^(?:gpu|그래픽\s*카드|글카)\s*(?:에는?|는|은)?\s*(?:예산[은는이가]?)?\s*(?:한\s*)?(.+?)\s*(?:정도|까지)?\s*(?:이야|이에요|예요|으로|로|써도\s*(?:돼|되요|됩니다)|쓸게(?:요)?|해\s*줘)?[.!]?$/i.exec(
      text.normalize("NFKC").trim(),
    );
  if (!match) return null;
  const raw = match[1];
  const [money] = raw.matchAll(amountPattern);
  const explicit = money?.[0] === raw;
  if (!explicit && !/^\d+(?:,\d{3})*(?:\.\d+)?$/.test(raw)) return null;
  const value = Number(raw.replaceAll(",", ""));
  const amount = explicit ? wonValue(money) : value < 10000 ? value * 10000 : value;
  return Number.isSafeInteger(amount) && amount > 0 && amount <= 1_000_000_000
    ? { amount, explicit }
    : null;
}

/** Only explicit requests change a design. Comparisons and hypothetical budgets stay in chat. */
export function designRevision(text: string): DesignRevision | null {
  const input = text.normalize("NFKC").trim();
  const negated = /말아|말고\s*싶|하지\s*마|바꾸지|변경하지|안\s*바|싶지\s*않|변경\s*없이/;
  if (hypothetical.test(input) || needsTowerBudget(input) || negated.test(input)) return null;
  const revise =
    /다시\s*(?:견적|설계|짜|구성)|(?:견적|설계|구성)\s*(?:을|를)?\s*(?:다시|짜\s*줘)|재견적|재설계/.test(
      input,
    );
  const amounts = [...input.matchAll(amountPattern)];
  const revision: DesignRevision = {};
  if (amounts.length === 1 && !/(?:부품|cpu|gpu|그래픽카드|메인보드)\s*예산/i.test(input)) {
    const [match] = amounts[0];
    const prefix = input.slice(0, amounts[0].index);
    const tail = input.slice(amounts[0].index + match.length);
    if (
      (/예산[은는이가을를]?\s*$/.test(prefix) ||
        (revise && (!prefix.trim() || /^(?:으?로|까지)\s*(?:전체\s*)?예산/.test(tail)))) &&
      (revise || /^(?:으로|로|이|가)?\s*(?:되었|됐|바꿔|바꾸|변경|올려|내려)/.test(tail)) &&
      !/^(?:을|를)?\s*(?:더|추가|늘려|올려|줄여)/.test(tail)
    ) {
      const budget = wonValue(amounts[0]);
      if (Number.isSafeInteger(budget) && budget > 0 && budget <= 1_000_000_000)
        revision.budget = budget;
    }
  }
  const display =
    /^(1080p|fhd|1440p|qhd|2160p|4k)\s*(?:으?로)\s*(?:맞춰\s*줘|해\s*줘|바꿔\s*줘)(?:\s*그럼)?[.!]?$/i.exec(
      input,
    );
  if (display)
    revision.resolution = /^(1080p|fhd)$/i.test(display[1])
      ? "fhd"
      : /^(1440p|qhd)$/i.test(display[1])
        ? "qhd"
        : "4k";
  const target = input.match(
    /(인텔|intel|amd|에이엠디)(?:\s*(?:cpu|씨피유))?\s*(?:으?로(?:만)?|걸로)\s*(?:다시\s*)?(?:바꾸고\s*싶(?:어요|어)|바꾸자|(?:바꿔|교체해|변경해|구성해|설계해|짜|해)\s*(?:주세요|줘|줄래요?|주라)|(?:재설계|재견적)해\s*줘)(?=$|[\s.!?,])/i,
  );
  const preference = input.match(
    /(인텔|intel|amd|에이엠디)\s*(?:cpu|씨피유)?\s*(?:만|을|를)?\s*(?:쓰고|하고)\s*싶/i,
  );
  if (preference && !/gpu|그래픽카드|라데온|아크|[?？]|싶지\s*않/i.test(input))
    revision.cpuBrand = /인텔|intel/i.test(preference[1]) ? "Intel" : "AMD";
  if (target && !/(?:gpu|그래픽카드)/i.test(input))
    revision.cpuBrand = /인텔|intel/i.test(target[1]) ? "Intel" : "AMD";
  return revision.budget || revision.cpuBrand || revision.resolution ? revision : null;
}

export function cpuCandidates(
  result: CandidateResult,
  brand: DesignRevision["cpuBrand"],
): CandidateResult {
  if (!brand) return result;
  const matches = ({ part }: CandidateResult["passed"][number]) =>
    part.brand?.trim().toLowerCase() === brand.toLowerCase();
  const passed = result.passed.filter(matches);
  const needsReview = result.needsReview.filter(matches);
  return {
    ...result,
    passed,
    needsReview,
    rejectedCount:
      result.rejectedCount +
      result.passed.length +
      result.needsReview.length -
      passed.length -
      needsReview.length,
    criteria: [...result.criteria, `CPU 브랜드: ${brand}`],
  };
}
