import type { components } from "../../api/pcSchema";

export type CatalogHealth = components["schemas"]["CatalogHealthOut"];

/** 출처 기록에 남은 값을 화면 말로 바꾼다. 모르는 값은 원문 그대로 둔다. */
const PROVENANCE_TEXT: Record<string, string> = {
  test: "시험 가격",
  unverified: "미검증",
  verified: "검증됨",
  USD_FX_REFERENCE: "달러 참고가 환산",
  GBP_ECB_REFERENCE: "영국 표시가 환산",
  SUPPORTED: "지원",
  CONDITIONAL: "조건부",
  UNSUPPORTED: "미지원",
};

export function provenanceText(value: string | null) {
  if (value === null) return "기록 없음";
  return PROVENANCE_TEXT[value] ?? value;
}

export function countOf(list: { value: string | null; count: number }[], value: string) {
  return list.find((item) => item.value === value)?.count ?? 0;
}
