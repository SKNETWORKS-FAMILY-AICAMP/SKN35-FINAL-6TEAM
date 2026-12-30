// 센터장 화면(2026-12-03 사용자 결정): 위 왼쪽 = 센터장과 대화(메신저), 위 오른쪽 = 부서별 이슈와 처리한 일,
// 아래 = 처리 현황(조직도), 화면 맨 아래에 따라오는 막대 = 오늘 할 일 체크리스트. 처리하기를 누른 건 하나를 채팅과 조직도가 함께 보여 준다.
import { now } from "../clock";
import { Say } from "../ui";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import type { PageProps } from "../AdminApp";
import type { PageKey } from "../menu";
import { api } from "../api";
import { briefs, briefTime, type Brief } from "../briefs";
import {
  approvalCase,
  caseSteps,
  dayProgress,
  markSource,
  sentFromHistory,
  numberCases,
  openCases,
  recordResult,
  ticketCase,
  type Case,
  type CaseSource,
} from "../centerCases";
import { ApprovalDetail } from "../components/ApprovalDetail";
import { Briefing, type DeptNote } from "../components/Briefing";
import { BriefText, PastBriefs } from "../components/BriefText";
import { PART, won } from "../format";
import { KIND_LABEL, nameOf, placeOf, resultOf, takeParcel, type HistoryItem } from "../history";
import {
  countRuns,
  DEPT_KEYS,
  DEPT_NAME,
  kstDay,
  type DeptKey,
  type NodeKey,
  type Step,
  type WorkRun,
} from "../homeData";
import { TicketCase } from "../components/TicketCase";
import { ledger, PO_STATUS, type ApprovalItem, type ApprovalKind } from "../ledger";
import { runSummary, type RunDetail } from "../runData";
import type { Dashboard, Ticket, TicketDetail } from "../types";
import { useData } from "../useData";
import { TicketModal } from "./IssuesPage";

interface TraceItem {
  node: NodeKey;
  who: string;
  text: string;
}
interface CenterBriefing extends Brief {
  work_hours: string;
  facts: Record<string, Record<string, unknown>>;
  trace: TraceItem[];
}
interface ChatReply {
  reply: string;
  by: string;
  departments: string[];
  trace: TraceItem[];
  records: HistoryItem[];
  /** 답을 만들 때 본 자료 이름 */
  basis: string[];
}
interface StockRow {
  part_id: number;
  name: string;
  on_hand: number;
  safety_stock: number;
  po_status: string | null;
}
interface Message {
  role: "center" | "me";
  text: string;
  by?: string;
  title?: string;
  /** 채팅에서 처리하는 승인 건 */
  item?: Case;
  /** 처리를 마친 뒤 다음 순번으로 넘어가는 버튼을 붙인다 */
  next?: boolean;
  basis?: string[];
  /** 처리 이력에서 보낸 기록 */
  records?: HistoryItem[];
  /** 이 답에서 센터장이 들른 부서 — 아래에 그 메뉴를 바로 열 수 있게 붙인다 */
  depts?: DeptKey[];
}

const QUICK = [
  "지금 이슈 뭐 있어?",
  "어제 상담 요약해 줘",
  "재고 부족한 거 발주서 내줄 수 있어?",
  "판매 분석에서 손볼 품목 있어?",
];

/** 센터장이 말한 부서를 바로 열 수 있게 하는 메뉴 (2026-12-30 사용자 지시).
 *  답 아래에 붙여, 직접 보셔야 하는 일은 그 화면에서 보고 정하시게 한다. */
const DEPT_GO: Record<DeptKey, [string, PageKey][]> = {
  cs: [
    ["상담 관리", "issues"],
    ["고객 관리", "customers"],
  ],
  sales: [
    ["판매 통계", "sales"],
    ["판매 분석", "marketing"],
  ],
  stock: [
    ["상품 관리", "stock"],
    ["발주·입고", "orders"],
  ],
  doc: [
    ["정책 관리", "documents"],
    ["작업 로그", "runs"],
  ],
};

/** 센터장이 대신 처리해도 되는 갈래인지. 직접 보셔야 하는 일은 체크를 권하지 않는다. */
const CAN_DELEGATE: Record<string, string> = {
  po: "발주·입고 에이전트에게 발주 확정을 맡깁니다.",
  block: "고객 관리 에이전트가 감지 기록을 한 번 더 보고 제한 검토로 올립니다.",
  agent: "고객 관리 에이전트에게 정지 처리를 맡깁니다.",
};

const QUICK_RECORD = ["왜 이렇게 처리됐어?", "누가 처리했어?", "다시 처리할 수 있어?"];

const recordTime = (iso: string) =>
  new Date(iso).toLocaleString("ko-KR", {
    timeZone: "Asia/Seoul",
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });

/** 오늘 것이 아니면 날짜를 앞에 붙인다 */
const briefDay = (iso: string) =>
  kstDay(iso) === kstDay(now()) ? "" : `${kstDay(iso).slice(5).replace("-", ".")} `;

const DONE_SIZE = 6;

// 질문 처리 기록: 센터장이 부서에 자료를 요청하고(down), 부서가 자료를 보내고(up), 센터장이 정리한다
function toSteps(trace: TraceItem[]): Step[] {
  const asked = DEPT_KEYS.filter((key) => trace.some((t) => t.node === key));
  return trace.map((t, i) => ({
    who: t.node === "center" ? t.who : `${t.who} → 센터장`,
    node: t.node,
    text: t.text,
    tone: "blue",
    flows:
      t.node === "center"
        ? i === 0
          ? asked.map((key) => `down:${key}` as const)
          : []
        : [`up:${t.node}` as const],
    result: t.node === "center" ? (i === 0 ? "자료 요청" : "답 정리") : "자료 전달",
  }));
}

/** 건마다 붙는 센터장의 말. 첫 줄은 사실, 그다음은 의견. 기록에 있는 사실만으로 만든다(AI 호출 없음). */
function commentOf(c: Case, stock: StockRow[], run: RunDetail | null): string {
  const item = c.item;
  if (!item)
    return c.tone === "red"
      ? "급한 이슈로 분류된 건입니다.\n제 의견은 다른 일보다 먼저 답을 드리는 쪽입니다. 늦어지면 클레임이 커질 수 있습니다."
      : "급하지 않은 이슈입니다.\n제 의견은 급한 일을 마친 뒤 보시는 쪽입니다.";
  if (item.kind === "po") {
    const lines = item.lines ?? [];
    const first = lines[0];
    if (!first)
      return "발주 초안에 품목이 없습니다.\n제 의견은 반려하고 재고를 다시 확인하는 쪽입니다.";
    const more = lines.length > 1 ? ` 외 ${lines.length - 1}종` : "";
    const now = stock.find((s) => s.part_id === first.part_id);
    const fact = `${first.name} ${first.quantity}개${more} 발주 초안입니다.`;
    if (!now) return `${fact}\n재고 기록을 찾지 못했습니다. 실제 수량을 확인하고 정해 주세요.`;
    const have = ` 지금 ${now.on_hand}개 남았고 기준은 ${now.safety_stock}개입니다.`;
    const after = now.on_hand + first.quantity;
    if (now.on_hand >= now.safety_stock)
      return `${fact}${have}\n제 의견은 서두르지 않는 쪽입니다. 지금 재고가 기준을 채웁니다.`;
    return after >= now.safety_stock
      ? `${fact}${have}\n제 의견은 승인입니다. 들어오면 ${after}개가 되어 기준을 채웁니다.`
      : `${fact}${have}\n제 의견은 승인하되 더 필요한지 보는 쪽입니다. 들어와도 ${after}개라 기준에 못 미칩니다.`;
  }
  if (item.kind === "hold") {
    const missing = run?.unregistered ?? [];
    if (missing.length) {
      const names = missing.map((part) => part.name);
      const more = names.length > 2 ? ` 외 ${names.length - 2}종` : "";
      return `재고에 없는 상품(${names.slice(0, 2).join(", ")}${more})이 있어 견적 처리가 멈췄습니다.\n제 의견은 재고에 먼저 등록하고 다시 처리하는 쪽입니다. 결제된 견적이라 오래 두지 않는 편이 좋습니다.`;
    }
    const why = run
      ? runSummary(run.run.status, run.steps).replace(/^멈춘 이유: /, "")
      : "이유를 확인하고 있습니다.";
    if (why.includes("등록되지 않은"))
      return `견적 처리가 멈췄습니다. 이유는 '${why}'였는데, 지금은 재고에 등록돼 있습니다.\n제 의견은 바로 다시 처리하는 쪽입니다.`;
    return `견적 처리가 멈췄습니다. ${why}\n제 의견은 견적 내용을 확인하고 다시 처리하는 쪽입니다.`;
  }
  if (item.kind === "agent")
    return item.action === "TEMPORARY_SUSPENSION"
      ? `고객 ${item.customer ?? "?"}의 상담이 욕설로 ${item.terminated_consultations ?? "?"}번 멈췄습니다.\n제 의견은 대화를 확인하신 뒤 기간을 정해 정지하는 쪽입니다. 다시 풀 수 있습니다.`
      : "자동 점검에서 올라온 일입니다.\n내용을 보고 승인할지 정해 주세요.";
  return `${item.customer ?? "고객"}님의 상담에서 비속어가 감지됐습니다.\n제 의견은 대화를 먼저 보시는 쪽입니다. 한 번 나온 말이면 감지 해제, 되풀이되면 차단을 권합니다.`;
}

/** 이미 결정이 난 승인 건의 결과 */
function doneLabel(item: ApprovalItem): string {
  if (item.kind === "po") return `발주 ${PO_STATUS[item.status]?.[0] ?? item.status}`;
  if (item.kind === "agent")
    return item.status === "APPROVED" ? "승인" : item.status === "REJECTED" ? "반려" : "취소";
  return item.status === "BLOCKED" ? "고객 차단" : "감지 해제";
}

const byLabel = (by?: string) =>
  !by
    ? ""
    : by === "local-rules"
      ? "규칙 문장(AI 호출 없음)"
      : `AI 문장 · ${by.replace("openai:", "")}`;

const FROM: Record<CaseSource | "brief", [string, string]> = {
  history: ["처리 이력", "blue"],
  work: ["업무 화면", "gray"],
  brief: ["브리핑", "gray"],
};
/** 할 일이 어디에서 넘어왔는지 */
function From({ source }: { source?: CaseSource }) {
  const [name, tone] = FROM[source ?? "brief"];
  return <span className={`chip from ${tone}`}>{name}</span>;
}

export function CenterPage({ staff, tick, go, toast, refresh, onError }: PageProps) {
  const { data: brief, reload: reloadBrief } = useData(
    () => briefs.now<CenterBriefing>(),
    [tick],
    onError,
  );
  const { data: dash, reload: reloadDashboard } = useData(
    () => api.get<Dashboard>("/api/admin/dashboard"),
    [tick],
    onError,
  );
  const { data: runs } = useData(() => api.get<WorkRun[]>("/api/admin/work/runs"), [tick], onError);
  const { data: stock } = useData(
    () => api.get<StockRow[]>("/api/admin/work/stock"),
    [tick],
    onError,
  );

  const { data: tickets } = useData(() => api.get<Ticket[]>("/api/admin/tickets"), [tick], onError);
  // 사람이 정해야 하는 일만 본다
  const { data: approvals } = useData(ledger.approvals, [tick], onError);
  // 순번: 정해진 순서대로. 한 번 처리했는데 아직 남은 것은 맨 뒤로
  const [tried, setTried] = useState<string[]>([]);
  // 체크한 건, 그리고 체크해서 차례로 보고 있는 건들
  const [picked, setPicked] = useState<string[]>([]);
  const [queue, setQueue] = useState<{ keys: string[]; at: number } | null>(null);
  // 할 일 막대: 평소에는 건수만, 펼치면 세부 내역
  const [listOpen, setListOpen] = useState(false);
  // 지금 조직도에 보이는 것: 건 하나, 방금 한 질문, 또는 없음
  const [active, setActive] = useState<Case | "ask" | null>(null);
  // 센터장에게 맡기겠다고 체크한 건 (2026-12-30 사용자 지시)
  const [trusted, setTrusted] = useState<string[]>([]);
  // 다시 처리해서 풀린 견적은 목록에서 사라지므로 여기 기억해 둔다
  const [solved, setSolved] = useState<Case[]>([]);
  // 처리 이력에서 보낸 건. 급하지 않은 이슈도 할 일에 넣고, 순서는 우선순위대로 한다
  const [sent, setSent] = useState(sentFromHistory);
  // 지금 채팅에서 묻고 있는 기록
  const [about, setAbout] = useState<string[]>([]);
  const loaded = tickets && approvals;
  const ordered = loaded ? openCases(tickets, approvals, sent) : [];
  const waiting = [
    ...ordered.filter((c) => !tried.includes(c.key)),
    ...tried.flatMap((key) => ordered.filter((c) => c.key === key)),
  ];
  const log = numberCases(ordered);
  const pick = waiting[0] ?? null;
  // 멈춘 견적은 실행 기록을 읽어야 이유를 말할 수 있다
  const heldIds = [...new Set([...waiting, ...(active && active !== "ask" ? [active] : [])])]
    .flatMap((c) => (c.item?.kind === "hold" && c.item.run_id ? [c.item.run_id] : []))
    .filter((id, i, all) => all.indexOf(id) === i);
  const { data: heldRuns } = useData(
    () => Promise.all(heldIds.map((id) => api.get<RunDetail>(`/api/admin/work/runs/${id}`))),
    [heldIds.join(), tick],
    onError,
  );

  const [ticket, setTicket] = useState<number | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [trace, setTrace] = useState<TraceItem[] | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const chatRef = useRef<HTMLElement>(null);
  const flowRef = useRef<HTMLElement>(null);

  useEffect(() => {
    function refreshOnReturn() {
      if (document.visibilityState === "visible") {
        void reloadBrief();
        void reloadDashboard();
      }
    }
    document.addEventListener("visibilitychange", refreshOnReturn);
    return () => document.removeEventListener("visibilitychange", refreshOnReturn);
  }, [reloadBrief, reloadDashboard]);

  // 대화 맨 위 브리핑. 요청 브리핑은 대화 안에 따로 나오므로, 새 출근 후·퇴근 전 브리핑일 때만 바꾼다
  const [opening, setOpening] = useState<Brief | null>(null);
  if (
    brief &&
    (!opening || (brief.kind !== "request" && brief.briefing_id !== opening.briefing_id))
  )
    setOpening(brief);
  const [past, setPast] = useState(false);
  const conversation: Message[] = opening
    ? [
        {
          role: "center",
          title: `${opening.title} (${briefDay(opening.at)}${briefTime(opening.at)} 기준)`,
          text: opening.text,
          by: "local-rules",
        },
        ...messages,
      ]
    : messages;
  const lastBrief = conversation.findLastIndex((m) => m.title);

  // 브리핑 하기: 지금 숫자로 새로 만들어 대화에 보여 주고 지난 브리핑에 남긴다
  async function makeBrief(question = "지금 브리핑해 줘") {
    if (busy) return;
    setMessages((list) => [...list, { role: "me", text: question }]);
    setText("");
    setBusy(true);
    try {
      const made = await briefs.make<CenterBriefing>();
      setMessages((list) => [
        ...list,
        {
          role: "center",
          title: `${made.title} (${briefTime(made.at)} 기준)`,
          text: made.text,
          by: "local-rules",
        },
      ]);
      setTrace(made.trace);
      setActive("ask");
    } catch (error) {
      onError(error);
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    const list = listRef.current;
    if (!messages.length) {
      list?.scrollTo({ top: 0 }); // 브리핑은 처음부터 읽는다
      return;
    }
    const card = list?.querySelector<HTMLElement>("[data-last-card]");
    list?.scrollTo({ top: card ? card.offsetTop - list.offsetTop : list.scrollHeight });
  }, [messages, busy, opening?.briefing_id]);

  // 그 건을 채팅으로 가져오고 조직도도 같은 건으로 바꾼다. 결정 버튼과 권한은 원래 화면과 같다.
  function start(c: Case, line: typeof queue = null, before = "") {
    const n = numberCases([c])[c.key].n;
    recordResult(c.key, undefined);
    setListOpen(false); // 막대가 채팅을 가리지 않게
    setQueue(line);
    setActive(c);
    setMessages((list) => [
      ...list.filter((m) => !m.item).map((m) => ({ ...m, next: false })),
      { role: "center", text: `${before}${n}번, ${c.who}: ${c.problem}`, item: c },
    ]);
    chatRef.current?.scrollIntoView({ block: "start", behavior: "smooth" });
  }

  // 체크한 건을 순번대로 하나씩 연다
  function startPicked() {
    const cases = waiting.filter((c) => picked.includes(c.key));
    if (!cases.length) return;
    setPicked([]);
    start(cases[0], { keys: cases.map((c) => c.key), at: 0 });
  }

  // 체크한 건 가운데 다음 것을 연다. 더 없으면 마무리 말을 남긴다. before는 방금 끝낸 건의 결과
  function advance(from: Case, before = "") {
    if (!queue) return false;
    const at = queue.keys.findIndex(
      (key, i) => i > queue.at && key !== from.key && ordered.some((c) => c.key === key),
    );
    if (at >= 0) {
      start(
        ordered.find((c) => c.key === queue.keys[at])!,
        { ...queue, at },
        before,
      );
      return true;
    }
    setMessages((list) => [
      ...list.filter((m) => !m.item),
      {
        role: "center",
        text: `${before}고르신 ${queue.keys.length}건을 모두 봤습니다.`,
        next: true,
      },
    ]);
    setQueue(null);
    return true;
  }

  function decided(c: Case, message: string) {
    // 맡기기를 체크한 건은 센터장이 대신 처리한 것으로 적는다
    if (trusted.includes(c.key)) {
      message = `${message} (센터장이 담당 에이전트에게 맡아 처리)`;
      setTrusted((list) => list.filter((other) => other !== c.key));
    }
    recordResult(c.key, message);
    setActive(c);
    if (c.item?.kind === "hold") setSolved((list) => [...list.filter((d) => d.key !== c.key), c]);
    const said = `${log[c.key]?.n}번 건: ${message}`;
    if (!advance(c, `${said}\n`))
      setMessages((list) => [
        ...list.map((m) => ({
          ...m,
          item: m.item?.key === c.key ? undefined : m.item,
          next: false,
        })),
        { role: "center", text: said, next: true },
      ]);
    setTried((list) => [...list.filter((k) => k !== c.key), c.key]);
    toast(message);
    refresh();
  }

  // 이슈 창에서 상태를 완료로 바꿨을 때도 같은 건으로 끝낸다
  async function ticketChanged(id: number) {
    refresh();
    try {
      const { ticket: t } = await api.get<TicketDetail>(`/api/admin/tickets/${id}`);
      if (t.status === "DONE" && active !== "ask" && active?.key === `ticket:${id}`)
        decided(active, "이슈를 완료로 바꿨습니다.");
    } catch (error) {
      onError(error);
    }
  }

  // records: 처리 이력에서 보낸 기록. asked가 거짓이면 처리 과정만 정리하고, 참이면 그 기록에 대한 질문에 답한다
  async function send(question: string, records: string[] = [], asked = false, show = false) {
    const q = question.trim();
    if (!q || busy) return;
    if (!records.length && q.includes("브리핑")) {
      if (!/어제|지난|이전|저번/.test(q)) return makeBrief(q);
      setText("");
      return setPast(true);
    }
    const history = conversation.slice(-6).map((m) => ({ role: m.role, text: m.text }));
    setMessages((list) => [...list, { role: "me", text: q }]);
    setText("");
    setBusy(true);
    try {
      const r = await api.post<ChatReply>("/api/admin/center/chat", {
        message: q,
        history,
        records,
        asked,
      });
      setMessages((list) => [
        ...list,
        {
          role: "center",
          text: r.reply,
          by: r.by,
          basis: r.basis,
          records: show ? r.records : undefined,
          // 센터장이 들른 부서의 메뉴를 답 아래에 붙인다 (직접 보실 일을 바로 열게)
          depts: r.departments.filter((d): d is DeptKey => DEPT_KEYS.includes(d as DeptKey)),
        },
      ]);
      setTrace(r.trace);
      setActive("ask");
    } catch (error) {
      onError(error);
      setMessages((list) => [
        ...list,
        { role: "center", text: "답을 만들지 못했습니다. 잠시 뒤 다시 물어봐 주세요." },
      ]);
    } finally {
      setBusy(false);
    }
  }

  // 처리 이력이나 다른 화면에서 보낸 기록을 받는다. 결정하러 온 것이면 바로 그 건을 열고, 이력이면 처리 과정을 정리해 보여 준다
  const arrive = useEffectEvent(() => {
    const parcel = takeParcel();
    if (!parcel || !tickets || !approvals) return;
    refresh(); // 보낸 건이 메뉴 옆 숫자에도 들어가게
    const open = openCases(tickets, approvals, parcel.keys).filter((c) =>
      parcel.keys.includes(c.key),
    );
    markSource(open, parcel.direct ? "work" : "history");
    setSent(sentFromHistory());
    if (parcel.direct && open.length === 1) return start(open[0]);
    setAbout(parcel.keys);
    void send(
      parcel.note || `처리 이력에서 기록 ${parcel.keys.length}건을 보냅니다. 정리해 주세요.`,
      parcel.keys,
      !!parcel.note,
      true,
    );
  });
  const ready = !!(dash && runs && stock && tickets && approvals && brief);
  useEffect(() => {
    if (ready) arrive();
  }, [ready]);

  if (!dash || !runs || !stock || !tickets) return <p className="v17 note">불러오는 중…</p>;

  const counts = countRuns(runs);
  const short = stock.filter((s) => s.on_hand < s.safety_stock);
  const live = dash.cards;
  const docCount = brief?.facts["운영 관리"]?.["등록된 정책·규정 문서"];
  const waitingOf = (kind: ApprovalKind) => waiting.filter((c) => c.item?.kind === kind).length;
  const notes: Record<DeptKey, DeptNote> = {
    cs: {
      job: "상담을 이슈로 정리하고 이관·법령을 1차로 봅니다. 비속어는 고객 관리가 한 번 더 봅니다.",
      facts: [
        `끝나지 않은 상담 ${live.consultations_live}건`,
        `미완료 이슈 ${live.open_tickets}건, 급함 ${live.urgent_tickets}건`,
        `제한 검토 ${live.abuse_open}건`,
      ],
    },
    sales: {
      job: "판매 통계로 숫자를 맞추고, 판매 분석으로 품목에 손쓸 곳을 찾습니다.",
      facts: [
        `오늘 결제 ${live.orders_today}건`,
        `오늘 매출 ${won(live.sales_today)}`,
        `멈춘 견적 ${waitingOf("hold")}건`,
      ],
    },
    stock: {
      job: "상품 관리로 재고를 보고, 발주·입고로 서류를 발급하고 받습니다.",
      facts: [`부족 ${PART} ${short.length}종`, `확정 전 발주 초안 ${waitingOf("po")}건`],
    },
    doc: {
      job: "정책 문서를 보관하고, 작업 로그에 처리 기록을 남깁니다.",
      facts: [
        `정책 문서 ${docCount === undefined ? "-" : `${String(docCount)}건`}`,
        `오늘 작업 ${counts.today}건, 실패 ${counts.failed}건`,
      ],
    },
  };
  // 처리한 일: 끝낸 이슈 + 결정이 난 승인 건. 자동으로 끝난 견적은 한 줄로 센다
  const done = [
    ...tickets
      .filter((t) => t.status === "DONE")
      .map((t) => ({
        ...ticketCase(t),
        result: "이슈 완료",
        at: t.closed_at ?? t.created_at,
      })),
    ...(approvals ?? [])
      .filter((a) => !a.open)
      .map((a) => ({
        ...approvalCase(a),
        result: doneLabel(a),
        at: runs.find((r) => a.kind === "po" && r.run_id === a.run_id)?.updated_at ?? a.at,
      })),
  ].sort((a, b) => b.at.localeCompare(a.at));
  const lastCard = messages.at(-1)?.item || messages.at(-1)?.records ? messages.length - 1 : -1;
  const commentFor = (c: Case) =>
    commentOf(c, stock, heldRuns?.find((h) => h.run.run_id === c.item?.run_id) ?? null);
  const result = active && active !== "ask" ? (log[active.key]?.result ?? null) : null;
  const steps =
    active === "ask"
      ? toSteps(trace ?? [])
      : active
        ? caseSteps(active, commentFor(active).split("\n")[0], result)
        : [];
  const stop = steps.findIndex((s) => s.wait);
  const reached = Math.max(0, stop < 0 || result ? steps.length - 1 : stop);
  // 오늘 끝낸 건: 결과가 있고 할 일 목록에서 실제로 빠진 것만(다시 처리했는데 또 멈춘 견적은 남는다)
  const finished: (Case & { result?: string })[] = [
    ...solved.filter((c) => !waiting.some((w) => w.key === c.key)),
    ...done,
  ]
    .filter((c) => log[c.key])
    .sort((a, b) => log[a.key].n - log[b.key].n);
  // 오늘 번호를 받았는데 할 일에서 빠졌고 내용을 다시 읽을 수 없는 건(다시 처리로 풀린 견적 등)
  const cleared = Object.entries(log)
    .filter(([key]) => ![...waiting, ...finished].some((c) => c.key === key))
    .sort(([, a], [, b]) => a.n - b.n);
  const chosen = waiting.filter((c) => picked.includes(c.key));
  const day = dayProgress(waiting, done);
  const level = day.percent >= 80 ? "green" : day.percent >= 40 ? "amber" : "red";
  const stuck = active && active !== "ask" && waiting.some((c) => c.key === active.key);
  const urgent = waiting.filter((c) => c.ticket && c.tone === "red").slice(0, 3);
  const held = runs.filter((r) => r.status === "ESCALATED" || r.status === "WAITING_APPROVAL");

  return (
    <div className="v17 center">
      <h1 className="sr">센터장</h1>
      <div className="ctop">
        <section className="box chat" aria-label="센터장" ref={chatRef}>
          <h2>
            센터장 <small>{brief ? `근무 ${brief.work_hours}` : ""}</small>
            <span className="briefbtns">
              <button type="button" onClick={() => makeBrief()} disabled={busy}>
                브리핑 하기
              </button>
              <button type="button" onClick={() => setPast(true)}>
                지난 브리핑
              </button>
            </span>
          </h2>
          <div className="msgs" ref={listRef}>
            {conversation.map((m, i) => (
              <div
                key={i}
                className={`msg ${m.role}${m.item ? " card" : ""}`}
                data-last-card={
                  brief && i === lastCard + 1 && (m.item || m.records) ? "" : undefined
                }
              >
                {m.role === "center" && <span className="who-tag">센터장</span>}
                <div className="bubble">
                  {m.title && <b className="mtitle">{m.title}</b>}
                  {m.role === "center" ? <BriefText text={m.text} /> : m.text}
                  {m.item && <BriefText text={commentFor(m.item)} />}
                  {m.title && i === lastBrief && pick && (
                    <div className="first">
                      <b>먼저 하실 일</b>
                      <span className={`chip ${pick.tone}`}>{pick.tag}</span>
                      <span className="what">
                        {log[pick.key]?.n}번 {pick.who}, {pick.problem}
                      </span>
                      <button type="button" className="textlink" onClick={() => start(pick)}>
                        처리하기 ›
                      </button>
                    </div>
                  )}
                </div>
                {m.item && (
                  <div className="v2 inchat">
                    {queue && queue.keys.length > 1 && (
                      <div className="queuebar">
                        <b>
                          고른 {queue.keys.length}건 중 {queue.at + 1}번째
                        </b>
                        <button type="button" onClick={() => advance(m.item!)}>
                          {queue.at + 1 < queue.keys.length
                            ? "건너뛰고 다음 건"
                            : "건너뛰고 마치기"}
                        </button>
                      </div>
                    )}
                    {/* 조회가 아니라 실제로 바꾸는 일은 한 번 확인을 받는다 (2026-12-30 사용자 지시).
                        체크하면 센터장이 담당 에이전트에게 맡아 처리하고, 체크하지 않으면
                        관리자님이 아래 단추로 직접 정하신다. */}
                    {m.item.item && CAN_DELEGATE[m.item.item.kind] && (
                      <label className="delegate">
                        <input
                          type="checkbox"
                          checked={trusted.includes(m.item.key)}
                          onChange={(e) => {
                            const key = m.item!.key;
                            setTrusted((list) =>
                              e.target.checked
                                ? [...list, key]
                                : list.filter((other) => other !== key),
                            );
                          }}
                        />
                        <span>
                          <b>센터장에게 맡기기</b>
                          <small>{CAN_DELEGATE[m.item.item.kind]}</small>
                        </span>
                      </label>
                    )}
                    {m.item.ticket ? (
                      <TicketCase
                        key={m.item.key}
                        id={m.item.ticket.ticket_id}
                        staff={staff}
                        tick={tick}
                        onOpen={() => setTicket(m.item!.ticket!.ticket_id)}
                        onDone={(message) => decided(m.item!, message)}
                        onError={onError}
                      />
                    ) : (
                      <ApprovalDetail
                        key={m.item.key}
                        item={approvals?.find((a) => a.key === m.item?.key) ?? m.item.item!}
                        isAdmin={staff.role === "ADMIN"}
                        go={go}
                        tick={tick}
                        refresh={refresh}
                        toast={(message) => decided(m.item!, message)}
                        onError={onError}
                      />
                    )}
                    <button
                      type="button"
                      className="textlink toflow"
                      onClick={() =>
                        flowRef.current?.scrollIntoView({ block: "start", behavior: "smooth" })
                      }
                    >
                      처리 현황에서 보기 ↓
                    </button>
                  </div>
                )}
                {!!m.depts?.length && (
                  <div className="deptgo">
                    <small>직접 보시려면</small>
                    {m.depts.flatMap((key) =>
                      DEPT_GO[key].map(([label, page]) => (
                        <button
                          key={`${key}${page}`}
                          type="button"
                          className="textlink"
                          onClick={() => go(page)}
                        >
                          {label} ›
                        </button>
                      )),
                    )}
                  </div>
                )}
                {!!m.records?.length && (
                  <ul className="records" aria-label="보낸 기록">
                    {m.records.map((r) => {
                      const { who, problem } = nameOf(r);
                      const c = ordered.find((o) => o.key === r.key);
                      const outcome = resultOf(r, kstDay(now()));
                      const place = placeOf(r);
                      return (
                        <li key={r.key}>
                          <span className={`chip ${outcome.tone}`}>{outcome.text}</span>
                          <span className="what">
                            <b>
                              {KIND_LABEL[r.kind]}: {who}, {problem}
                            </b>
                            {r.request !== problem && (
                              <span className="req">요청: {r.request}</span>
                            )}
                            <ol>
                              {r.story?.map((s, i) => (
                                <li key={i}>
                                  <mark className={s.dept ?? "person"}>{s.who}</mark>
                                  <span>{s.text}</span>
                                  <small>{s.at ? recordTime(s.at) : "시각 기록 없음"}</small>
                                </li>
                              ))}
                            </ol>
                          </span>
                          {c ? (
                            <button type="button" className="textlink" onClick={() => start(c)}>
                              처리하기 ›
                            </button>
                          ) : r.open ? (
                            <span className="chip green">처리 끝</span>
                          ) : r.ticket_id ? (
                            <button
                              type="button"
                              className="textlink"
                              onClick={() => setTicket(r.ticket_id!)}
                            >
                              이슈 다시 보기 ›
                            </button>
                          ) : (
                            place && (
                              <button
                                type="button"
                                className="textlink"
                                onClick={() => go(place.page, place.query)}
                              >
                                {place.label} ›
                              </button>
                            )
                          )}
                        </li>
                      );
                    })}
                  </ul>
                )}
                {m.next && pick && (
                  <button type="button" className="textlink nextone" onClick={() => start(pick)}>
                    다음 처리하기: {log[pick.key]?.n}번 {pick.who} ›
                  </button>
                )}
                {m.by && (
                  <small className="by">
                    {!!m.basis?.length && `본 자료: ${m.basis.join(", ")}. `}
                    {byLabel(m.by)}
                  </small>
                )}
              </div>
            ))}
            {busy && (
              <div className="msg center">
                <span className="who-tag">센터장</span>
                <div className="bubble muted">자료를 보고 있습니다…</div>
              </div>
            )}
          </div>
          <div className="quick">
            {about.length > 0 && (
              <span className="about">
                보낸 기록 {about.length}건에 대해 묻는 중
                <button type="button" onClick={() => setAbout([])}>
                  그만 묻기
                </button>
              </span>
            )}
            {(about.length ? QUICK_RECORD : QUICK).map((q) => (
              <button
                key={q}
                type="button"
                onClick={() => send(q, about, about.length > 0)}
                disabled={busy}
              >
                {q}
              </button>
            ))}
          </div>
          <form
            className="ask"
            onSubmit={(e) => {
              e.preventDefault();
              void send(text, about, about.length > 0);
            }}
          >
            <input
              value={text}
              onChange={(e) => setText(e.target.value)}
              maxLength={500}
              placeholder={
                about.length
                  ? "보낸 기록으로 무엇을 할지 적어 주세요 (예: 왜 멈췄는지 알려 줘)"
                  : "무엇이든 물어보세요 (예: CPU 목록을 바꾸면 어떨까?)"
              }
              aria-label="센터장에게 보낼 질문"
            />
            <button type="submit" disabled={busy || !text.trim()}>
              보내기
            </button>
          </form>
        </section>

        <div className="cright">
          <section className="box depts" aria-label="부서별 이슈">
            <h2>부서별 이슈</h2>
            <div className="dept">
              <h3>
                <button type="button" className="textlink" onClick={() => go("issues")}>
                  <mark className="cs">{DEPT_NAME.cs}</mark> ›
                </button>
                <span>
                  이슈 {dash.cards.open_tickets} · 제한 검토 {dash.cards.abuse_open}
                </span>
              </h3>
              <ul>
                {urgent.map((c) => (
                  <li key={c.key}>{c.problem}</li>
                ))}
                {!urgent.length && <li className="muted">급한 이슈 없음</li>}
              </ul>
            </div>
            <div className="dept">
              <h3>
                <button type="button" className="textlink" onClick={() => go("sales")}>
                  <mark className="sales">판매 관리</mark> ›
                </button>
                <span>
                  오늘 결제 {dash.cards.orders_today} · 멈춤 {waitingOf("hold")}
                </span>
              </h3>
              <ul>
                {held.slice(0, 2).map((r) => (
                  <li key={r.run_id}>
                    {r.source_ref.replace("quote:", "견적 ")}번{" "}
                    {r.status === "ESCALATED" ? "사람 확인 필요" : "발주 확정 대기"}
                  </li>
                ))}
                {!held.length && <li className="muted">멈춘 견적 없음</li>}
              </ul>
            </div>
            <div className="dept">
              <h3>
                <button type="button" className="textlink" onClick={() => go("stock")}>
                  <mark className="stock">재고 관리</mark> ›
                </button>
                <span>부족 {short.length}종</span>
              </h3>
              <ul>
                {short.slice(0, 2).map((s) => (
                  <li key={s.part_id}>
                    {s.name} (남음 {s.on_hand} / 기준 {s.safety_stock})
                  </li>
                ))}
                {!short.length && <li className="muted">부족 {PART} 없음</li>}
              </ul>
            </div>
            <div className="dept">
              <h3>
                <button type="button" className="textlink" onClick={() => go("documents")}>
                  <mark className="doc">운영 관리</mark> ›
                </button>
                <span>
                  정책 {docCount === undefined ? "-" : String(docCount)} · 오늘 작업 {counts.today}
                </span>
              </h3>
              <ul>
                {counts.failed > 0 ? (
                  <li>작업 실패 {counts.failed}건 — 작업 로그에서 확인해 주세요</li>
                ) : (
                  <li className="muted">실패한 작업 없음</li>
                )}
                <li className="muted">법령 점검은 아직 없습니다</li>
              </ul>
            </div>
          </section>
          <section className="box donebox" aria-label="처리한 일">
            <h2>
              처리한 일 <small>최근 {Math.min(done.length, DONE_SIZE)}건</small>
            </h2>
            <ul>
              {counts.completed > 0 && (
                <li>
                  <mark className="sales">판매 관리</mark>
                  <span className="what">오늘 견적 {counts.completed}건 재고 반영</span>
                  <small>자동 처리</small>
                </li>
              )}
              {done.slice(0, DONE_SIZE).map((d) => (
                <li key={d.key}>
                  <mark className={d.dept}>{DEPT_NAME[d.dept]}</mark>
                  <span className="what" title={`${d.who}, ${d.problem}`}>
                    {log[d.key] && `${log[d.key].n}번 `}
                    {d.who}, {d.problem}
                  </span>
                  <small>{d.result}</small>
                </li>
              ))}
              {!done.length && !counts.completed && (
                <li className="muted">
                  {approvals ? "아직 처리한 일이 없습니다." : "불러오는 중…"}
                </li>
              )}
            </ul>
            <button type="button" className="textlink" onClick={() => go("approve")}>
              처리 이력에서 전체 보기 ›
            </button>
          </section>
        </div>
      </div>

      <section id="brief" aria-labelledby="cTitle" ref={flowRef}>
        <div className="bhead">
          <div>
            <h2 id="cTitle">처리 현황</h2>
            <p>
              {active === "ask"
                ? "방금 질문을 어느 부서가 처리했는지 보여 줍니다."
                : active
                  ? `${log[active.key]?.n}번 건: ${active.who}, ${active.problem}`
                  : "지금 처리 중인 건이 없습니다."}
            </p>
          </div>
          {active && active !== "ask" && (
            <span className={`chip ${result ? (stuck ? "amber" : "green") : "blue"}`}>
              {result ? (stuck ? "아직 남아 있음" : "처리 끝") : "처리 중"}
            </span>
          )}
        </div>
        <Briefing
          key={active === "ask" ? `ask${messages.length}` : (active?.key ?? "idle")}
          steps={steps}
          reached={reached}
          notes={notes}
          idle="아래 오늘 할 일에서 처리하기를 누르거나 센터장에게 질문하면, 그 일이 부서를 거치는 과정을 여기서 보여 줍니다."
        />
        <p className="bfoot">
          <Say>
            센터장 답은 지금 규칙 문장입니다(AI 호출 없음). 발주 확정과 고객 차단은 사람이 정합니다.
          </Say>
        </p>
      </section>
      <section className="check" aria-label="오늘 할 일 체크리스트">
        {day.total > 0 && (
          <div
            className={`dayline ${level}`}
            role="progressbar"
            aria-label="오늘 할 일 진행률"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={day.percent}
          >
            <i style={{ width: `${day.percent}%` }} />
          </div>
        )}
        <div className="chead">
          <h3>오늘 할 일</h3>
          {day.total > 0 && <b className={`pct ${level}`}>{day.percent}%</b>}
          <b>{loaded ? `전체 ${day.total}건 중 ${waiting.length}건 남음` : "불러오는 중…"}</b>
          <span className="lefts">
            {day.groups
              .filter((g) => g.left)
              .map((g) => `${g.name} ${g.left}`)
              .join(", ")}
          </span>
          <button
            type="button"
            className="more"
            aria-expanded={listOpen}
            onClick={() => setListOpen(!listOpen)}
          >
            {listOpen ? "접기 ▼" : "펼치기 ▲"}
          </button>
        </div>
        {listOpen && (
          <div className="clist">
            <ul className="prio" aria-label="우선순위별 남은 일">
              {day.groups.map((g) => (
                <li key={g.name}>
                  <b>{g.name}</b>
                  <span>
                    {g.left ? `${g.total}건 중 ${g.left}건 남음` : `${g.total}건 모두 끝냄`}
                  </span>
                  <span className="dayline green">
                    <i style={{ width: `${g.percent}%` }} />
                  </span>
                </li>
              ))}
            </ul>
            {waiting.length > 0 && (
              <div className="pickbar">
                <label>
                  <input
                    type="checkbox"
                    checked={chosen.length === waiting.length}
                    ref={(box) => {
                      if (box)
                        box.indeterminate = chosen.length > 0 && chosen.length < waiting.length;
                    }}
                    onChange={(e) => setPicked(e.target.checked ? waiting.map((c) => c.key) : [])}
                  />
                  전체 선택
                </label>
                <span>
                  {chosen.length
                    ? "고른 건을 위에서부터 하나씩 엽니다."
                    : "처리할 건을 체크해 주세요."}
                </span>
                <button
                  type="button"
                  className="bgo"
                  disabled={!chosen.length}
                  onClick={startPicked}
                >
                  {chosen.length ? `고른 ${chosen.length}건 처리하기` : "처리하기"}
                </button>
              </div>
            )}
            <ol>
              {waiting.map((c) => {
                const running = active !== "ask" && active?.key === c.key && !result;
                const on = picked.includes(c.key);
                return (
                  <li key={c.key} className={on || running ? "cur" : undefined}>
                    <label>
                      <input
                        type="checkbox"
                        checked={on}
                        onChange={() =>
                          setPicked(on ? picked.filter((k) => k !== c.key) : [...picked, c.key])
                        }
                      />
                      <b className="no">{log[c.key]?.n}번</b>
                      <span className={`chip ${c.tone}`}>{c.tag}</span>
                      <From source={log[c.key]?.from} />
                      <span className="what">
                        <b>
                          {c.who}, {c.problem}
                        </b>
                        {on &&
                          commentFor(c)
                            .split("\n")
                            .map((line) => (
                              <small key={line}>
                                <Say>{line}</Say>
                              </small>
                            ))}
                        {log[c.key]?.result && <small>아직 남아 있음: {log[c.key].result}</small>}
                      </span>
                      {running && <span className="chip blue">처리 중</span>}
                    </label>
                  </li>
                );
              })}
              {finished.map((d) => (
                <li key={d.key} className="fin">
                  <i aria-label="마침">✓</i>
                  <b className="no">{log[d.key].n}번</b>
                  <From source={log[d.key].from} />
                  <span className="what">
                    <b>
                      {d.who}, {d.problem}
                    </b>
                    <small>{log[d.key].result ?? d.result}</small>
                  </span>
                </li>
              ))}
              {cleared.map(([key, item]) => (
                <li key={key} className="fin">
                  <i aria-label="마침">✓</i>
                  <b className="no">{item.n}번</b>
                  <From source={item.from} />
                  <span className="what">
                    <b>{item.tag ?? "처리한 건"}</b>
                    <small>{item.result ?? "할 일에서 빠졌습니다."}</small>
                  </span>
                </li>
              ))}
            </ol>
            {loaded && !waiting.length && <p className="why">지금 처리할 일이 없습니다.</p>}
          </div>
        )}
      </section>
      {past && <PastBriefs onClose={() => setPast(false)} onError={onError} />}
      {ticket && (
        <TicketModal
          id={ticket}
          staff={staff}
          onClose={() => setTicket(null)}
          onError={onError}
          toast={toast}
          onChanged={() => void ticketChanged(ticket)}
        />
      )}
    </div>
  );
}
