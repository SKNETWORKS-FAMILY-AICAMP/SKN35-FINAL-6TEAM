// 센터장 브리핑: 업무 시작, 업무 종료, 관리자 요청. 서버가 글 그대로 보관한다.
import { api } from "./api";

export type BriefKind = "morning" | "evening" | "request";
export interface Brief {
  /** 아직 저장된 브리핑이 하나도 없을 때(업무 시작 전)는 번호가 없다 */
  briefing_id?: number;
  kind: BriefKind;
  title: string;
  text: string;
  at: string;
  made_by: string;
}

export const BRIEF_KIND: Record<BriefKind, string> = {
  morning: "업무 시작",
  evening: "업무 종료",
  request: "요청",
};

export const briefs = {
  now: <T extends Brief>() => api.get<T>("/api/admin/center/briefing"),
  make: <T extends Brief>() => api.post<T>("/api/admin/center/briefings", {}),
  past: () => api.get<Brief[]>("/api/admin/center/briefings"),
};

export const briefTime = (iso: string) =>
  new Date(iso).toLocaleTimeString("ko-KR", {
    timeZone: "Asia/Seoul",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
