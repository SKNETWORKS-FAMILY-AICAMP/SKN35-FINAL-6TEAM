// 센터장이 관리자와 처리하는 "건"(2026-12-23 사용자 결정): 체크리스트 → 처리하기 → 채팅·조직도가 같은 건을 보여 준다.
// 건 번호는 하루 기준(한국 시각)이고 이 브라우저에 저장한다. 고객 이름은 저장하지 않는다.
import { now } from "./clock";
import { adminMode, adminStorefront } from "./api";
import { kstDay, type DeptKey, type Step } from "./homeData";
import { approvalTitle, inOrder, type ApprovalItem, type ApprovalKind } from "./ledger";
import type { Ticket } from "./types";

export interface Case {
  key: string;
  tag: string;
  tone: "red" | "amber";
  /** 누구의(무엇의) */
  who: string;
  /** 어떤 문제 */
  problem: string;
  dept: DeptKey;
  at: string;
  item?: ApprovalItem;
  ticket?: Ticket;
}

const KIND: Record<ApprovalKind, Pick<Case, "tag" | "tone" | "dept">> = {
  hold: { tag: "보류 견적", tone: "red", dept: "sales" },
  agent: { tag: "이용 정지", tone: "red", dept: "cs" },
  block: { tag: "고객 확인", tone: "red", dept: "cs" },
  po: { tag: "발주", tone: "amber", dept: "stock" },
};
const TICKET_DEPT: Partial<Record<string, DeptKey>> = {
  SALES: "sales",
  STOCK: "stock",
  DOCS: "doc",
};

export const ticketCase = (ticket: Ticket): Case => ({
  key: `ticket:${ticket.ticket_id}`,
  tag:
    ticket.priority === "URGENT"
      ? "긴급 이슈"
      : ticket.priority === "HIGH"
        ? "급한 이슈"
        : "일반 이슈",
  tone: ticket.priority === "URGENT" || ticket.priority === "HIGH" ? "red" : "amber",
  who: ticket.customer ? `${ticket.customer}님` : `이슈 ${ticket.ticket_id}번`,
  problem: ticket.title,
  dept: TICKET_DEPT[ticket.department_code ?? ""] ?? "cs",
  at: ticket.created_at,
  ticket,
});

export function approvalCase(item: ApprovalItem): Case {
  const [who, problem] =
    item.kind === "po"
      ? [item.quote_id ? `견적 ${item.quote_id}번` : "재고", approvalTitle(item)]
      : item.kind === "hold"
        ? [`견적 ${item.quote_id ?? "?"}번`, "처리 멈춤 확인"]
        : [
            `${item.customer ?? "고객"}님`,
            item.kind === "agent" ? "반복 욕설, 이용 정지 여부" : "비속어 사용, 차단 여부",
          ];
  return { key: item.key, ...KIND[item.kind], who, problem, at: item.at, item };
}

const RANK: Record<string, number> = { URGENT: 0, HIGH: 1 };

/** 처리 순서: 급한 이슈(긴급 먼저) → 멈춘 견적 → 고객 확인 → 발주. 같은 종류는 오래된 것부터.
 *  급하지 않은 이슈는 처리 이력에서 보내 오늘 번호를 받은 것만 맨 뒤에 넣는다 */
export function openCases(
  tickets: Ticket[],
  approvals: ApprovalItem[],
  sent: string[] = [],
): Case[] {
  const numbered = dayLog().items;
  const issues = tickets
    .filter((t) => t.status !== "DONE")
    .sort(
      (a, b) =>
        (RANK[a.priority] ?? 2) - (RANK[b.priority] ?? 2) ||
        a.created_at.localeCompare(b.created_at),
    )
    .map((t) => ({ urgent: t.priority in RANK, c: ticketCase(t) }));
  return [
    ...issues.filter((i) => i.urgent).map((i) => i.c),
    ...inOrder(approvals.filter((a) => a.open)).map(approvalCase),
    ...issues
      .filter((i) => !i.urgent && (sent.includes(i.c.key) || numbered[i.c.key]))
      .map((i) => i.c),
  ];
}

/** 한 건이 부서를 거치는 순서. 가운데 "관리자 결정"에서 멈추고, 결정이 나면 끝까지 간다 */
export function caseSteps(c: Case, comment: string, result: string | null): Step[] {
  const wait: Step = {
    who: "센터장",
    node: "center",
    flows: [],
    tone: "amber",
    result: "관리자 결정",
    text: "관리자님이 채팅창에서 정하실 차례입니다.",
    wait: true,
  };
  const end = (dept: DeptKey, name: string): Step => ({
    who: `센터장 → ${name}`,
    node: dept,
    flows: [`down:${dept}`],
    tone: "green",
    result: "결과 전달",
    text: result ?? "관리자님이 정하시면 결과를 전달합니다.",
  });
  const report = (dept: DeptKey, name: string, label: string, text: string): Step => ({
    who: `${name} → 센터장`,
    node: "center",
    flows: [`up:${dept}`],
    tone: c.tone,
    result: label,
    text,
  });
  if (c.item?.kind === "po")
    return [
      {
        who: "판매 관리 → 재고 관리",
        node: "stock",
        flows: ["sales>stock"],
        tone: "blue",
        result: "재고 확인 요청",
        text: `${c.who} 판매 수량으로 재고 확인을 요청했습니다.`,
      },
      report("stock", "재고 관리", "발주 초안 보고", comment),
      wait,
      end("stock", "재고 관리"),
    ];
  if (c.item?.kind === "hold")
    return [
      {
        who: "센터장 → 판매 관리",
        node: "sales",
        flows: ["down:sales"],
        tone: "blue",
        result: "견적 검토",
        text: `${c.who} 검토를 맡겼습니다.`,
      },
      { who: "센터장", node: "center", flows: [], tone: "red", result: "처리 멈춤", text: comment },
      wait,
      end("sales", "판매 관리"),
    ];
  if (c.item)
    return [report("cs", "고객 관리", "고객 확인 요청", comment), wait, end("cs", "고객 관리")];
  const moved: Step[] =
    c.dept === "sales"
      ? [
          {
            who: "고객 관리 → 판매 관리",
            node: "sales",
            flows: ["cs>sales"],
            tone: "blue",
            result: "이슈 전달",
            text: `${c.who} 이슈를 판매에 넘겼습니다.`,
          },
        ]
      : [];
  const NAME: Record<DeptKey, string> = {
    cs: "고객 관리",
    sales: "판매 관리",
    stock: "재고 관리",
    doc: "운영 관리",
  };
  return [
    report("cs", "고객 관리", "이슈 보고", comment),
    ...moved,
    wait,
    end(c.dept, NAME[c.dept]),
  ];
}

// ── 하루 기준 건 번호와 처리 결과
interface DayLog {
  day: string;
  /** tag: 종류(우선순위별로 세는 데 쓴다). from: 센터장이 스스로 올린 건이면 비어 있다 */
  items: Record<string, { n: number; result?: string; tag?: string; from?: CaseSource }>;
}
export type CaseSource = "history" | "work";
const LOG_KEY = `adm-center-cases:${adminStorefront}${adminMode === "team" ? ":team" : ""}`;
let memory: DayLog | null = null;

function dayLog(): DayLog {
  const day = kstDay(now());
  // 다른 탭에서 처리한 것도 보이게 저장된 기록을 먼저 읽는다
  try {
    const saved = JSON.parse(window.localStorage.getItem(LOG_KEY) ?? "null") as DayLog | null;
    if (saved?.day === day && saved.items) return (memory = saved);
  } catch {
    // 저장소를 못 쓰면 이 화면을 여는 동안만 번호를 기억한다
  }
  return memory?.day === day ? memory : (memory = { day, items: {} });
}
function save(log: DayLog) {
  try {
    window.localStorage.setItem(LOG_KEY, JSON.stringify(log));
  } catch {
    // 위와 같다
  }
}

/** 오늘 처음 보이는 건에 다음 번호를 주고, 이미 있는 번호는 그대로 둔다 */
export function numberCases(cases: Case[]): DayLog["items"] {
  const log = dayLog();
  let next = Math.max(0, ...Object.values(log.items).map((i) => i.n)) + 1;
  const fresh = cases.filter((c) => !log.items[c.key]);
  for (const c of fresh) log.items[c.key] = { n: next++ };
  const moved = cases.filter((c) => log.items[c.key].tag !== c.tag);
  for (const c of moved) log.items[c.key] = { ...log.items[c.key], tag: c.tag };
  if (moved.length) save(log);
  return log.items;
}
/** 오늘 이 화면에서 번호를 받은 건인지 */
export const isNumbered = (key: string) => !!dayLog().items[key];
export function recordResult(key: string, result: string | undefined) {
  const log = dayLog();
  if (!log.items[key]) return;
  log.items[key] = { ...log.items[key], result };
  save(log);
}
/** 어디에서 넘어온 건인지 남긴다. 업무 화면에서 온 것은 이미 할 일에 있던 건이면 바꾸지 않는다 */
export function markSource(cases: Case[], from: CaseSource) {
  const known = new Set(Object.keys(dayLog().items));
  numberCases(cases);
  const log = dayLog();
  for (const c of cases)
    if (from === "history" || !known.has(c.key)) log.items[c.key] = { ...log.items[c.key], from };
  save(log);
}
export const sentFromHistory = () =>
  Object.entries(dayLog().items)
    .filter(([, i]) => i.from === "history")
    .map(([key]) => key);

// ── 우선순위별 진행률. 오늘 번호를 받은 건이 전체이고, 할 일에서 빠진 건이 끝낸 것이다
export const PRIORITIES: { name: string; tags: string[] }[] = [
  { name: "급한 이슈", tags: ["긴급 이슈", "급한 이슈"] },
  { name: "보류 견적", tags: ["보류 견적"] },
  { name: "고객 확인", tags: ["고객 확인", "이용 정지"] },
  { name: "발주", tags: ["발주"] },
  { name: "일반 이슈", tags: ["일반 이슈"] },
];
export interface Progress {
  total: number;
  left: number;
  /** 끝낸 비율(0~100). 다 끝나기 전에는 100이 되지 않게 내림한다 */
  percent: number;
}
const progress = (total: number, left: number): Progress => ({
  total,
  left,
  percent: total ? Math.floor(((total - left) / total) * 100) : 0,
});
export function dayProgress(waiting: Case[], done: Case[]) {
  const left = new Set(waiting.map((c) => c.key));
  const tagOf = new Map(done.map((c) => [c.key, c.tag]));
  const all = Object.entries(dayLog().items).map(([key, i]) => ({
    open: left.has(key),
    tag: i.tag ?? tagOf.get(key),
  }));
  const of = (items: typeof all) => progress(items.length, items.filter((i) => i.open).length);
  return {
    ...of(all),
    groups: PRIORITIES.map(({ name, tags }) => ({
      name,
      ...of(all.filter((i) => i.tag && tags.includes(i.tag))),
    })).filter((g) => g.total),
  };
}
