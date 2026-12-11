// 판매 정책 입력값 검사. 범위는 서버(service.update_policy)와 같고, 할인율만 화면에서 %로 받는다.
import { CATEGORY_LABEL } from "./format";
import type { Policy } from "./types";

type NumberKey = Exclude<keyof Policy, "categories">;

export const POLICY_FIELDS: {
  key: NumberKey;
  label: string;
  unit: string;
  min: number;
  max: number;
}[] = [
  { key: "shipping_fee", label: "기본 배송비", unit: "원", min: 0, max: 100_000 },
  { key: "free_shipping_over", label: "무료 배송 기준", unit: "원", min: 0, max: 100_000_000 },
  { key: "assembly_fee", label: "조립비", unit: "원", min: 0, max: 1_000_000 },
  { key: "discount_rate", label: "할인율", unit: "%", min: 0, max: 50 },
  { key: "quote_valid_days", label: "견적 유효기간", unit: "일", min: 1, max: 90 },
  { key: "return_days", label: "반품 가능 기간", unit: "일", min: 7, max: 90 },
];

export interface PolicyDraft {
  values: Record<NumberKey, string>;
  categories: string[];
}

const toScreen = (key: NumberKey, value: number) =>
  key === "discount_rate" ? Math.round(value * 1000) / 10 : value;

export function policyDraft(policy: Policy): PolicyDraft {
  const values = Object.fromEntries(
    POLICY_FIELDS.map((f) => [f.key, String(toScreen(f.key, policy[f.key]))]),
  ) as Record<NumberKey, string>;
  return { values, categories: [...policy.categories] };
}

export function checkPolicy(draft: PolicyDraft): { next: Policy; errors: string[] } {
  const errors: string[] = [];
  const order = Object.keys(CATEGORY_LABEL);
  const next = { categories: order.filter((c) => draft.categories.includes(c)) } as Policy;
  for (const field of POLICY_FIELDS) {
    const raw = draft.values[field.key].trim();
    const value = Number(raw);
    const isRate = field.key === "discount_rate";
    if (
      raw === "" ||
      !Number.isFinite(value) ||
      value < field.min ||
      value > field.max ||
      (!isRate && !Number.isInteger(value))
    ) {
      errors.push(
        `${field.label}: ${field.min.toLocaleString()}~${field.max.toLocaleString()}${field.unit}${isRate ? "" : " 정수"}`,
      );
    }
    next[field.key] = isRate ? Math.round(value * 10) / 1000 : value;
  }
  if (!next.categories.length) errors.push("취급 분야를 하나 이상 고르세요");
  return { next, errors };
}

const show = (key: NumberKey, value: number) =>
  `${toScreen(key, value).toLocaleString()}${POLICY_FIELDS.find((f) => f.key === key)!.unit}`;
const showCategories = (list: string[]) =>
  Object.keys(CATEGORY_LABEL)
    .filter((c) => list.includes(c))
    .map((c) => CATEGORY_LABEL[c])
    .join("·");

/** next가 없으면 저장된 값 전체 [이름, 값, ""], 있으면 바뀐 항목만 [이름, 이전, 이후] */
export function policyChanges(saved: Policy, next?: Policy): [string, string, string][] {
  const rows: [string, string, string][] = POLICY_FIELDS.map((f) => [
    f.label,
    show(f.key, saved[f.key]),
    next ? show(f.key, next[f.key]) : "",
  ]);
  rows.push([
    "취급 분야",
    showCategories(saved.categories),
    next ? showCategories(next.categories) : "",
  ]);
  return next ? rows.filter(([, before, after]) => before !== after) : rows;
}
