import type { AdminDomain } from "../../features/pc-consult/seller/adminSession";
import { INTERIOR_DOMAIN } from "./interior";
import { PC_DOMAIN } from "./pc";

/** 업종별 설정을 공용 관리자 화면에 전달하는 형식. */
export interface AdminDomainConfig {
  id: AdminDomain;
  /** 화면 위에 보이는 업종 이름 */
  label: string;
  /** 판매 단위를 부르는 말 */
  itemNoun: string;
  /** 카탈로그 분류 코드 → 화면 이름. 정해진 순서로 보인다 */
  categories: readonly { code: string; label: string }[];
  /** 상품 검색 칸 안내 */
  searchHint: string;
  /** 이 도메인 서버에 실제로 연결된 화면 */
  connected: {
    catalogHealth: boolean;
    consultations: boolean;
    stock: boolean;
  };
  /** 상담 엔진의 업무팀. 처리 방식은 지금 서버 코드 기준이다 */
  teams: Record<string, TeamInfo>;
  /** 상담 설문 값 → 화면 말 (상담 방식·목적) */
  surveyLabels: Record<string, string>;
}

export interface TeamInfo {
  label: string;
  actor: "ai" | "rule" | "tool" | "human";
  does: string;
}

export const ADMIN_DOMAINS: Record<AdminDomain, AdminDomainConfig> = {
  pc: PC_DOMAIN,
  interior: INTERIOR_DOMAIN,
};

export function categoryLabel(config: AdminDomainConfig, code: string) {
  return config.categories.find((item) => item.code === code)?.label ?? code;
}

export function categoryOrder(config: AdminDomainConfig, code: string) {
  const index = config.categories.findIndex((item) => item.code === code);
  return index === -1 ? config.categories.length : index;
}

export function teamInfo(config: AdminDomainConfig, team: string | null): TeamInfo | null {
  if (!team) return null;
  return config.teams[team] ?? { label: team, actor: "tool", does: "" };
}

export function surveyText(
  config: AdminDomainConfig,
  survey: { mode?: string | null; budget?: number | null; purposes?: string[] } | null,
) {
  if (!survey) return "설문 전";
  const parts = [
    survey.mode ? (config.surveyLabels[survey.mode] ?? survey.mode) : null,
    survey.budget ? `예산 ${survey.budget.toLocaleString("ko-KR")}원` : null,
    (survey.purposes ?? []).map((value) => config.surveyLabels[value] ?? value).join("·") || null,
  ];
  return parts.filter(Boolean).join(" · ");
}
