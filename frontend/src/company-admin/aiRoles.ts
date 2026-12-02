// AI·사람 직원 화면의 'AI 담당' 설명. 로컬 어드민 코드를 읽고 정리한 고정 설명이며 서버에서 받아 오는 값이 아니다.
import type { PageKey } from "./menu";

export type Way = "AI" | "LOCAL" | "RULE" | "NONE";

export interface AiRole {
  id: string;
  name: string;
  job: string;
  way: Way;
  code: boolean;
  input: string;
  output: string;
  human: string;
  fail: string;
  memo?: string;
  link?: [string, PageKey];
}

export const WAY_LABEL: Record<Way, [string, "blue" | "gray"]> = {
  AI: ["AI 호출", "blue"],
  LOCAL: ["로컬 판별 (외부 AI 없음)", "gray"],
  RULE: ["규칙 코드", "gray"],
  NONE: ["미정", "gray"],
};

export const AI_ROLES: AiRole[] = [
  {
    id: "abuse",
    name: "욕설 감지",
    job: "고객 메시지에서 욕설 검사",
    way: "LOCAL",
    code: true,
    input: "고객이 보낸 메시지",
    output: "가림 처리한 문장과 감지 기록",
    human: "차단·해제는 관리자가 결정",
    fail: "애매하면 '욕설 의심(검토 필요)'으로 남김",
    memo: "욕설 사전과 글자 조각 통계 분류를 서버 안에서 실행합니다.",
    link: ["상담·이슈 보기", "issues"],
  },
  {
    id: "handoff",
    name: "전달 에이전트",
    job: "상담 내용을 직원용으로 요약",
    way: "AI",
    code: true,
    input: "상담 목적·요구 사항, 최근 대화, 결제 견적",
    output: "전달 요약, 고객 요청, 직원 확인 항목",
    human: "직원이 확인 항목을 직접 확인",
    fail: "AI 키가 없거나 호출에 실패하면 로컬 규칙으로 요약",
    memo: "요약을 만든 주체(모델 이름 또는 로컬 규칙)를 구분합니다.",
    link: ["상담·이슈 보기", "issues"],
  },
  {
    id: "triage",
    name: "업무 보조 에이전트",
    job: "이슈 분류, 팀 배정, 처리 제안",
    way: "AI",
    code: true,
    input: "전달 요약과 기업 문서에서 찾은 근거",
    output: "유형·담당 부서·우선순위·제목·처리 제안",
    human: "처리와 상태 변경은 직원이 함",
    fail: "AI 키가 없거나 호출에 실패하면 로컬 규칙으로 분류",
    memo: "받은 근거 문단만 인용하고, 받지 않은 문단 표시는 지웁니다.",
    link: ["기업 문서 보기", "documents"],
  },
  {
    id: "sales",
    name: "판매 담당",
    job: "결제 견적 합계 대조",
    way: "RULE",
    code: true,
    input: "결제 견적과 품목",
    output: "합계 일치 여부",
    human: "합계가 다르면 멈추고 사람에게 올림",
    fail: "한 번 다시 시도한 뒤 사람에게 올림",
    memo: "결제만으로 자동 시작하지는 않습니다. 지금은 실행 API를 불러야 시작합니다.",
    link: ["실행 기록 보기", "runs"],
  },
  {
    id: "stock",
    name: "재고 담당",
    job: "재고 차감, 부족 검사, 발주 수량 계산",
    way: "RULE",
    code: true,
    input: "대조가 끝난 견적의 품목",
    output: "재고 변동 기록, 발주 수량",
    human: "차감은 승인 없이 기록(제안값), 발주 확정은 사람 승인",
    fail: "등록 안 된 부품이나 수량 문제는 사람에게 올림",
    link: ["실행 기록 보기", "runs"],
  },
  {
    id: "head",
    name: "센터장 검토",
    job: "각 담당이 낸 값을 다시 계산해 비교",
    way: "RULE",
    code: true,
    input: "담당이 낸 값과 저장된 조회 결과",
    output: "통과 또는 반려",
    human: "두 번 모두 반려되면 사람에게 올림",
    fail: "사람에게 올림",
    memo: "AI 판단이나 사람 승인이 아닌 규칙 검사입니다.",
    link: ["실행 기록 보기", "runs"],
  },
  {
    id: "doc",
    name: "서류 도구",
    job: "발주서 초안 파일 만들기",
    way: "RULE",
    code: true,
    input: "발주 수량",
    output: "발주서 초안(CSV)",
    human: "확정·반려는 사람이 함",
    fail: "실행 실패로 기록",
    memo: "설계에서 서류는 담당 직원이 아니라 도구로 정했습니다. 발송 기능은 없습니다.",
    link: ["실행 기록 보기", "runs"],
  },
  {
    id: "claim",
    name: "상담·클레임 처리 흐름",
    job: "비속어 이후의 대응 순서",
    way: "NONE",
    code: false,
    input: "-",
    output: "-",
    human: "-",
    fail: "-",
    memo: "설계만 있고 실행 코드는 아직 없습니다. 지금은 욕설 감지와 사람의 차단 결정까지입니다.",
  },
];
