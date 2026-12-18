// 센터장 화면(2026-12-03 사용자 결정): 위 왼쪽 = 센터장과 대화(메신저), 위 오른쪽 = 부서별 이슈,
// 아래 = 원형 테이블. 질문하면 센터장이 어느 부서에서 무엇을 가져왔는지 원형과 기록으로 해설한다.
import { useEffect, useRef, useState } from "react";
import type { PageProps } from "../AdminApp";
import { api } from "../api";
import { Briefing } from "../components/Briefing";
import { buildStory, countRuns, type NodeKey, type Step, type WorkRun } from "../homeData";
import type { Dashboard } from "../types";
import { useData } from "../useData";

interface TraceItem {
  node: NodeKey;
  who: string;
  text: string;
}
interface CenterBriefing {
  kind: "morning" | "evening";
  title: string;
  text: string;
  work_hours: string;
  trace: TraceItem[];
}
interface ChatReply {
  reply: string;
  by: string;
  departments: string[];
  trace: TraceItem[];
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
}

const QUICK = [
  "어제 상담 요약해 줘",
  "오늘 판매 어때?",
  "재고 부족한 거 있어?",
  "내가 정할 일 뭐 있어?",
];

function toSteps(trace: TraceItem[]): Step[] {
  return trace.map((t, i) => ({
    who: t.who,
    node: t.node,
    text: t.text,
    tone: "blue",
    result: t.node === "center" ? (i === 0 ? "요청" : "정리") : "자료 전달",
  }));
}

const byLabel = (by?: string) =>
  !by
    ? ""
    : by === "local-rules"
      ? "규칙 문장(AI 호출 없음)"
      : `AI 문장 · ${by.replace("openai:", "")}`;

export function CenterPage({ staff, tick, go, onError }: PageProps) {
  const { data: brief, reload: reloadBrief } = useData(
    () => api.get<CenterBriefing>("/api/admin/center/briefing"),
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

  const [messages, setMessages] = useState<Message[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [trace, setTrace] = useState<TraceItem[] | null>(null);
  const [view, setView] = useState<"ask" | "today">("today");
  const listRef = useRef<HTMLDivElement>(null);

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

  const conversation: Message[] = brief
    ? [{ role: "center", title: brief.title, text: brief.text, by: "local-rules" }, ...messages]
    : messages;

  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight });
  }, [messages, busy, brief?.title]);

  async function send(question: string) {
    const q = question.trim();
    if (!q || busy) return;
    const history = conversation.slice(-6).map((m) => ({ role: m.role, text: m.text }));
    setMessages((list) => [...list, { role: "me", text: q }]);
    setText("");
    setBusy(true);
    try {
      const r = await api.post<ChatReply>("/api/admin/center/chat", { message: q, history });
      setMessages((list) => [...list, { role: "center", text: r.reply, by: r.by }]);
      setTrace(r.trace);
      setView("ask");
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

  if (!dash || !runs || !stock) return <p className="v17 note">불러오는 중…</p>;

  const counts = countRuns(runs);
  const todaySteps = buildStory(counts, dash.cards.abuse_open);
  const askSteps = trace ? toSteps(trace) : [];
  const steps = view === "ask" ? askSteps : todaySteps;
  const tickets = dash.todo.filter((t) => t.kind === "ticket").slice(0, 3);
  const short = stock.filter((s) => s.on_hand < s.safety_stock);
  const held = runs.filter((r) => r.status === "ESCALATED" || r.status === "WAITING_APPROVAL");

  return (
    <div className="v17 center">
      <h1 className="sr">센터장</h1>
      <div className="ctop">
        <section className="box chat" aria-label="센터장과 대화">
          <h2>
            센터장과 대화 <small>{brief ? `${brief.title} · 근무 ${brief.work_hours}` : ""}</small>
          </h2>
          <div className="msgs" ref={listRef}>
            {conversation.map((m, i) => (
              <div key={i} className={`msg ${m.role}`}>
                {m.role === "center" && <span className="who-tag">센터장</span>}
                <div className="bubble">
                  {m.title && <b className="mtitle">{m.title}</b>}
                  {m.text}
                </div>
                {m.by && <small className="by">{byLabel(m.by)}</small>}
              </div>
            ))}
            {busy && (
              <div className="msg center">
                <span className="who-tag">센터장</span>
                <div className="bubble muted">부서에 자료를 요청하는 중…</div>
              </div>
            )}
          </div>
          <div className="quick">
            {QUICK.map((q) => (
              <button key={q} type="button" onClick={() => send(q)} disabled={busy}>
                {q}
              </button>
            ))}
          </div>
          <form
            className="ask"
            onSubmit={(e) => {
              e.preventDefault();
              void send(text);
            }}
          >
            <input
              value={text}
              onChange={(e) => setText(e.target.value)}
              maxLength={500}
              placeholder="센터장에게 물어보세요 (예: 오늘 클레임 정리해 줘)"
              aria-label="센터장에게 보낼 질문"
            />
            <button type="submit" disabled={busy || !text.trim()}>
              보내기
            </button>
          </form>
        </section>

        <section className="box depts" aria-label="부서별 이슈">
          <h2>부서별 이슈</h2>
          <div className="dept">
            <h3>
              <button type="button" className="textlink" onClick={() => go("issues")}>
                상담·클레임 ›
              </button>
              <span>
                이슈 {dash.cards.open_tickets} · 비속어 {dash.cards.abuse_open}
              </span>
            </h3>
            <ul>
              {tickets.map((t) => (
                <li key={t.ref_id}>{t.title}</li>
              ))}
              {!tickets.length && <li className="muted">급한 이슈 없음</li>}
            </ul>
          </div>
          <div className="dept">
            <h3>
              <button type="button" className="textlink" onClick={() => go("quotes")}>
                판매 ›
              </button>
              <span>
                오늘 결제 {dash.cards.orders_today} · 멈춤 {counts.escalated}
              </span>
            </h3>
            <ul>
              {held.slice(0, 2).map((r) => (
                <li key={r.run_id}>
                  {r.source_ref.replace("quote:", "견적 ")}번{" "}
                  {r.status === "ESCALATED" ? "사람 확인 필요" : "발주 승인 대기"}
                </li>
              ))}
              {!held.length && <li className="muted">멈춘 견적 없음</li>}
            </ul>
          </div>
          <div className="dept">
            <h3>
              <button type="button" className="textlink" onClick={() => go("stock")}>
                재고 ›
              </button>
              <span>부족 {short.length}종</span>
            </h3>
            <ul>
              {short.slice(0, 2).map((s) => (
                <li key={s.part_id}>
                  {s.name} (남음 {s.on_hand} / 기준 {s.safety_stock})
                </li>
              ))}
              {!short.length && <li className="muted">부족 부품 없음</li>}
            </ul>
          </div>
          <div className="dept">
            <h3>
              <span className="plain">서류·경영</span>
              <span className="chip gray">준비 중</span>
            </h3>
            <ul>
              <li className="muted">법령 점검·서류함은 아직 없습니다</li>
            </ul>
          </div>
        </section>
      </div>

      <section id="brief" aria-labelledby="cTitle">
        <div className="bhead">
          <div>
            <h2 id="cTitle">센터장 밑에서 일하는 부서</h2>
            <p>
              {view === "ask"
                ? "방금 질문을 어느 부서가 어떻게 처리했는지 보여 줍니다."
                : `${staff.display_name}님, 오늘 결제 견적 처리 흐름입니다 (최근 실행 50건 안에서 셈).`}
            </p>
          </div>
          <div className="seg" role="group" aria-label="원형에 보여 줄 내용">
            <button
              type="button"
              aria-pressed={view === "ask"}
              disabled={!trace}
              onClick={() => setView("ask")}
            >
              방금 질문 처리
            </button>
            <button type="button" aria-pressed={view === "today"} onClick={() => setView("today")}>
              오늘 업무 처리
            </button>
          </div>
        </div>
        <Briefing
          key={`${view}|${steps.map((s) => s.text).join("|")}`}
          steps={steps}
          coreLabel={view === "ask" ? "질문 처리" : "처리 흐름"}
          empty={
            view === "ask"
              ? "센터장에게 질문하면 여기서 처리 과정을 보여 줍니다."
              : "오늘 실행한 업무 기록이 없습니다. 결제 견적 처리가 실행되면 순서대로 나옵니다."
          }
        />
        <p className="bfoot">
          자료 모으기와 부서 고르기는 코드가 합니다(토큰 0). 센터장 답의 AI 문장은 지금 꺼져 있어
          규칙 문장으로 답합니다. 발주 확정·고객 차단은 사람이 정합니다.
        </p>
      </section>
    </div>
  );
}
