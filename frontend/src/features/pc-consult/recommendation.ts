import type { Candidate, CandidateResult, Part, Quote, ValidationResult } from "./types";

function passed(validation: ValidationResult, partial: boolean) {
  return (
    validation?.basis === "api" &&
    validation.status === "PASS" &&
    !!validation.checks?.length &&
    validation.checks.every((c) => c.status === "PASS" || (partial && c.status === "PENDING"))
  );
}

export function evidence(validation: ValidationResult, code: string) {
  const matches = validation.checks.filter((c) => c.code === code);
  const check = matches[0];
  if (matches.length !== 1 || check.status !== "PASS") return;
  const sources = check.sources?.filter((s) => {
    if (!s.title?.trim() || !URL.canParse(s.url)) return false;
    const url = new URL(s.url);
    return url.protocol === "https:" && !url.username && !url.password;
  });
  if (sources?.length) return { ...check, sources };
}

export function recommended(candidate: Partial<Candidate>) {
  const v = candidate.validation;
  if (!candidate.recommended || v?.status !== "PASS") return false;
  if (v.basis === "demo") return true;
  return passed(v, true) && !!candidate.reason?.trim() && !!evidence(v, "DESIGN_RANK");
}

/** 재설계와 일괄 위임은 같은 후보, 가격, 추가 팬과 근거를 검사한다. */
export function automaticSelection(result: CandidateResult, budget: number, locked?: Part) {
  if (result.basis !== "api" || result.handoff?.required) return;
  const pick = result.passed.find((c) =>
    locked
      ? c.part.source_key === locked.source_key && c.part.current_price === locked.current_price
      : c.recommended && c.part.specs.cooling_type !== "case_fan",
  );
  if (!pick || !passed(pick.validation, true) || (!locked && !recommended(pick))) return;
  const fan = result.passed.find((c) => c.recommended && c.part.specs.cooling_type === "case_fan");
  const fans = locked?.cooling?.fans ?? (fan ? [{ part: fan.part, quantity: 1 }] : []);
  let total = pick.part.current_price ?? Infinity;
  for (const { part, quantity } of fans) {
    const option = result.passed.find((c) => c.part.part_id === part.part_id);
    const current = result.fans?.find((p) => p.part_id === part.part_id);
    if (
      !option ||
      !passed(option.validation, true) ||
      current?.current_price !== part.current_price ||
      option.part.current_price !== part.current_price
    )
      return;
    total += (part.current_price ?? Infinity) * quantity;
  }
  if (total <= budget) return { candidate: pick, fans };
}

export function verifiedQuote(quote: Quote, budget: number, needsMemory: boolean) {
  return (
    !quote.handoff?.required &&
    !quote.reviewItems?.length &&
    quote.total_amount <= budget &&
    passed(quote.validation, false) &&
    quote.validation.workflow_status === "completed" &&
    (!needsMemory || !!evidence(quote.validation, "RAM_QVL"))
  );
}
