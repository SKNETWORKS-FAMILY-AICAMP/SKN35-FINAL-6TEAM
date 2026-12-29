// 고객 관리: 고객 조회 · 우수 고객 · 이용 제한 내역 · 고객 카드 팝업 (2026-12-28 개편)
import { Say } from "../ui";
import { useEffect, useState } from "react";
import type { PageProps } from "../AdminApp";
import { api } from "../api";
import { Chip, Seg, type ChipTone } from "../components/v2";
import { nowMs } from "../clock";
import { CATEGORY_LABEL, when, won } from "../format";
import { kstDay } from "../homeData";
import type {
  BlockHistoryRow,
  ChatLine,
  CustomerCounts,
  CustomerDetail,
  CustomerInsight,
  CustomerNote,
  CustomerRow,
  FlagRow,
  HandoffRow,
  InsightGroup,
  Message,
} from "../types";
import { useData } from "../useData";

// 용어는 콜센터 기준 (2026-12-28 사용자 결정): 차단 → 이용 제한.
const FLAG_STATUS: Record<FlagRow["status"], [string, ChipTone]> = {
  OPEN: ["검토 대기", "red"],
  REQUESTED: ["제한 요청됨", "amber"],
  BLOCKED: ["제한 처리", "gray"],
  DISMISSED: ["해제", "green"],
};
type State = "ALL" | CustomerRow["status"];

// 이용 제한 기간의 단위 (2026-12-28 사용자 지시: 숫자를 직접 넣는다).
const UNITS: [string, string][] = [
  ["minute", "분"],
  ["hour", "시간"],
  ["day", "일"],
];
// 자주 쓰는 기간. 누르면 숫자 칸이 그 값으로 찬다.
const QUICK: [number, string, string][] = [
  [30, "minute", "30분"],
  [1, "hour", "1시간"],
  [1, "day", "1일"],
  [7, "day", "7일"],
  [30, "day", "30일"],
];
/** 얼마나 제한하는지 한 줄로 (2026-12-28). */
function spanWords(how: "span" | "until" | "forever", n: number, unit: string, until: string) {
  if (how === "forever") return "풀 때까지";
  if (how === "until") return `${until.replace("T", " ")} 까지`;
  return `${n}${UNITS.find(([k]) => k === unit)?.[1] ?? ""}`;
}

/** 고객 관리 에이전트와 묻고 답하는 칸 (2026-12-28 사용자 요청).
    고객 명단 전체를 자료로 주고 묻는다. 고객 한 사람에 대해 물으면 그 아이디를 적어 보낸다. */
function CustomerChat({
  onError,
  toast,
  tick,
  about,
  onClearAbout,
}: {
  onError: (e: unknown) => void;
  toast: (m: string) => void;
  /** 고객 카드에서 넘어오면 올라간다. 대화를 다시 읽는 신호다 (2026-12-28) */
  tick: number;
  /** 지금 이야기하는 고객의 아이디. 없으면 명단 전체 이야기다 */
  about: string;
  onClearAbout: () => void;
}) {
  const [lines, setLines] = useState<ChatLine[] | null>(null);
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const { data } = useData(() => api.get<ChatLine[]>("/api/admin/customers/chat"), [tick], onError);
  const shown = lines ?? data ?? [];
  // 밖에서 새 말이 들어오면(고객 카드에서 넘어옴) 그것부터 보인다
  useEffect(() => {
    setLines(null);
  }, [tick]);

  const ask = async (text: string) => {
    const word = text.trim();
    if (!word || busy) return;
    setBusy(true);
    try {
      setLines(await api.post<ChatLine[]>("/api/admin/customers/ask", { question: word }));
      setSaid("");
    } catch (e) {
      onError(e);
      toast("AI 가 답하지 못했습니다.");
    } finally {
      setBusy(false);
    }
  };

  // 자주 묻는 말. 눌러서 바로 보낼 수 있다. 고객 하나를 보고 있으면 그에 맞게 바뀐다.
  const HINTS = about
    ? [
        `${about} 고객에게 지금 무엇을 해 주면 좋을까요?`,
        `${about} 고객의 비속어 기록은 이용 제한을 볼 만한가요?`,
        `${about} 고객과 비슷한 고객이 또 있나요?`,
      ]
    : [
        "지금 가장 눈여겨볼 고객 묶음은 어디인가요?",
        "상담만 하고 안 산 고객에게 무엇을 해 보면 좋을까요?",
        "제한 검토 대상 중 먼저 볼 고객은 누구인가요?",
      ];

  return (
    <section className="box cuchat" aria-label="고객 관리 에이전트">
      <h3 className="cuboxh">
        고객 관리 에이전트
        {about && (
          <>
            {" "}
            <Chip tone="blue">{about} 고객을 보는 중</Chip>{" "}
            <button type="button" className="lnk" onClick={onClearAbout}>
              명단 전체로
            </button>
          </>
        )}
      </h3>
      <ol className="cuchatlog">
        {shown.map((c) => (
          <li key={c.chat_id} className={c.role}>
            <b>{c.role === "ai" ? "에이전트" : c.said_by}</b>
            <p>{c.body}</p>
            <small>{when(c.said_at)}</small>
          </li>
        ))}
        {!shown.length && (
          <li className="ai">
            <b>에이전트</b>
            <p>
              고객 명단을 보고 있습니다. 어떤 고객을 먼저 챙길지, 왜 그런지 물어보세요. 이름·연락처
              자료는 없습니다.
            </p>
          </li>
        )}
        {busy && (
          <li className="ai">
            <b>에이전트</b>
            <p>생각하는 중…</p>
          </li>
        )}
      </ol>
      <div className="cuhints">
        {HINTS.map((h) => (
          <button type="button" key={h} className="pick" disabled={busy} onClick={() => ask(h)}>
            {h}
          </button>
        ))}
      </div>
      <div className="cunote">
        <input
          value={said}
          maxLength={1000}
          placeholder={
            about ? `${about} 고객에 대해 이어서 물어보세요` : "고객 관리에 대해 물어보세요"
          }
          aria-label="에이전트에게 묻기"
          disabled={busy}
          onChange={(e) => setSaid(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") ask(said);
          }}
        />
        <button
          type="button"
          className="act"
          disabled={busy || !said.trim()}
          onClick={() => ask(said)}
        >
          보내기
        </button>
      </div>
    </section>
  );
}

/** 접었다 펴는 칸 (2026-12-28 사용자 지시: 팝업이 너무 길다). */
function Fold({
  title,
  summary,
  open,
  children,
}: {
  title: string;
  summary: string;
  open?: boolean;
  children: React.ReactNode;
}) {
  return (
    <details className="cufold" open={open}>
      <summary>
        <span className="cumark" aria-hidden="true" />
        <b>{title}</b>
        <small>{summary}</small>
      </summary>
      {children}
    </details>
  );
}

// 구매 기록으로 매긴 관리 등급 (2026-12-28 사용자 결정).
// 용어는 콜센터 기준: 우수 고객 · 구매 고객 · 상담 고객 · 이용 제한.
const GRADE: Record<CustomerRow["grade"], [string, ChipTone]> = {
  vip: ["우수 고객", "green"],
  buyer: ["구매 고객", "blue"],
  talker: ["상담 고객", "gray"],
  blocked: ["이용 제한", "red"],
};

function rowBadge(c: CustomerRow) {
  // 등급을 먼저 보이고, 비속어 기록이 있으면 '제한 검토' 를 덧붙인다 (2026-12-28).
  const [name, tone] = GRADE[c.grade];
  return (
    <>
      <Chip tone={tone}>{name}</Chip>
      {c.status !== "BLOCKED" && c.flags ? <Chip tone="amber">제한 검토 {c.flags}</Chip> : null}
    </>
  );
}

// '대화 보기'를 펼쳤을 때만 불러온다
function Talk({
  consultationId,
  name,
  onError,
}: {
  consultationId: number;
  name: string;
  onError: (e: unknown) => void;
}) {
  const [open, setOpen] = useState(false);
  const { data } = useData(
    () =>
      open
        ? api.get<Message[]>(`/api/admin/consultations/${consultationId}/messages`)
        : Promise.resolve(null),
    [consultationId, open],
    onError,
  );
  return (
    <details
      onToggle={(e) => {
        if (e.currentTarget.open) setOpen(true);
      }}
    >
      <summary>대화 보기</summary>
      <ol className="cutalk">
        {data ? (
          data.map((m) => (
            <li key={m.message_id}>
              <b>{m.role === "user" ? name : "AI 상담"}</b> {m.content}
              {m.flag_status ? " (비속어 가림)" : ""}
            </li>
          ))
        ) : (
          <li>불러오는 중…</li>
        )}
      </ol>
    </details>
  );
}

type DetailProps = {
  userId: number;
  onChanged: () => void;
  /** 이 고객을 에이전트 대화창으로 옮길 때 부른다 (2026-12-28 사용자 지시) */
  onAgent: (who: string) => void;
} & Pick<PageProps, "go" | "onError" | "toast">;

function Detail({ userId, go, onError, toast, onChanged, onAgent }: DetailProps) {
  const { data, setData, reload } = useData(
    () => api.get<CustomerDetail>(`/api/admin/customers/${userId}`),
    [userId],
    onError,
  );
  const [reason, setReason] = useState("");
  const [asking, setAsking] = useState<"block" | "unblock" | null>(null);
  // 얼마나 제한할지 (2026-12-28 사용자 지시: 숫자를 직접 넣는다)
  const [how, setHow] = useState<"span" | "until" | "forever">("span");
  const [spanN, setSpanN] = useState(7);
  const [spanUnit, setSpanUnit] = useState("day");
  const [until, setUntil] = useState("");
  // 고객에게 붙이는 쪽지 (2026-12-28 사용자 요청)
  const [note, setNote] = useState("");
  const [message, setMessage] = useState("");
  // 이 고객 하나를 넘기거나 에이전트에 묻는다 (2026-12-28 사용자 지시)
  const [sending, setSending] = useState(false);

  const hand = async (target: "SALES" | "CENTER") => {
    if (sending || !data) return;
    setSending(true);
    try {
      await api.post<HandoffRow[]>("/api/admin/customers/handoffs", {
        target,
        title: `${data.customer.display_name} 고객 한 명`,
        note: "고객 카드에서 넘김",
        user_ids: [userId],
      });
      toast(`${target === "SALES" ? "판매 관리" : "센터장"}에 넘겼습니다.`);
    } catch (e) {
      onError(e);
    } finally {
      setSending(false);
    }
  };

  // 이 고객을 위 대화창으로 옮긴다. 거기서 이어 물으면 이 고객 이야기가 계속된다.
  const askAgent = async () => {
    if (sending || !data) return;
    setSending(true);
    try {
      const c = data.customer;
      const who = c.login_id ?? `고객 #${userId}`;
      const spentNow = data.quotes.reduce((sum, q) => sum + q.total_amount, 0);
      // 이 고객의 내역을 질문에 실어 보낸다. 대화창이 이 고객을 두고 이어진다.
      await api.post<ChatLine[]>("/api/admin/customers/ask", {
        question:
          `${who} 고객을 보고 있습니다. 상담 ${data.consultations.length}건 · ` +
          `결제 ${data.quotes.length}건 ${won(spentNow)} · 비속어 기록 ${data.flags.length}건 · ` +
          `지금 ${c.status === "BLOCKED" ? "이용 제한" : "이용 중"}. ` +
          `이 고객은 어떤 상태이고, 이용 제한을 볼 만한지 아니면 우대할 만한지 알려 주세요.`,
      });
      onAgent(who);
    } catch (e) {
      onError(e);
      toast("AI 가 답하지 못했습니다.");
    } finally {
      setSending(false);
    }
  };

  if (!data) return <p className="empty">불러오는 중…</p>;
  const customer = data.customer;
  const blocked = customer.status === "BLOCKED";
  const spent = data.quotes.reduce((sum, q) => sum + q.total_amount, 0);
  const pending = data.flags.some((f) => f.status === "OPEN" || f.status === "REQUESTED");

  async function run(task: () => Promise<void>, done: string) {
    try {
      await task();
      setMessage(done);
      toast(done);
      setAsking(null);
      setReason("");
      onChanged();
    } catch (e) {
      onError(e);
    }
  }
  const spanName = spanWords(how, spanN, spanUnit, until);
  const change = (kind: "block" | "unblock") =>
    run(
      async () =>
        setData(
          await api.post<CustomerDetail>(`/api/admin/customers/${userId}/${kind}`, {
            reason,
            // 제한에만 쓰인다. 셋 다 비면 풀 때까지다 (2026-12-28)
            amount: how === "span" ? spanN : 0,
            unit: spanUnit,
            until: how === "until" ? until : "",
          }),
        ),
      kind === "block" ? `이용을 제한했습니다 (${spanName}).` : "이용 제한을 풀었습니다.",
    );
  const dismiss = (flagId: number) =>
    run(async () => {
      await api.post(`/api/admin/abuse-flags/${flagId}/dismiss`);
      await reload();
    }, "감지 기록을 해제했습니다.");
  const addNote = () =>
    run(async () => {
      const notes = await api.post<CustomerNote[]>(`/api/admin/customers/${userId}/notes`, {
        body: note,
      });
      setData({ ...data!, notes });
      setNote("");
    }, "메모를 남겼습니다.");

  const reasonInput = (placeholder: string) => (
    <label className="cuwhy">
      사유
      <input
        value={reason}
        maxLength={300}
        onChange={(e) => setReason(e.target.value)}
        placeholder={placeholder}
      />
    </label>
  );
  let control;
  if (asking) {
    control = (
      <>
        <p>
          {asking === "block" ? (
            <>
              <b>{customer.display_name}</b> 고객의 이용을 제한할까요?
              <br />
              기간: <b>{spanName}</b> · 사유: <b>{reason}</b>
              <br />
              제한 동안 이 고객은 <b>새 상담을 열 수 없습니다.</b> 지난 상담 이력은 그대로 보입니다.
            </>
          ) : (
            <>{customer.display_name} 고객의 이용 제한을 풀까요?</>
          )}
        </p>
        <button
          type="button"
          className={`act ${asking === "block" ? "danger" : "go"}`}
          onClick={() => change(asking)}
        >
          {asking === "block" ? "제한 확정" : "해제 확정"}
        </button>
        <button type="button" className="act" onClick={() => setAsking(null)}>
          취소
        </button>
      </>
    );
  } else if (blocked) {
    control = (
      <>
        <p>
          <Say>
            <b>이용이 제한된 고객입니다.</b>
          </Say>
        </p>
        <button type="button" className="act" onClick={() => setAsking("unblock")}>
          제한 풀기
        </button>
      </>
    );
  } else {
    control = (
      <>
        {pending && (
          <p>
            <b>검토를 기다리는 비속어 기록이 있습니다.</b>
          </p>
        )}
        {reasonInput("제한할 때 필수")}
        <div className="cuspan">
          <span className="culab">얼마나</span>
          {/* 숫자를 직접 넣는다. 단위는 분·시간·일 (2026-12-28 사용자 지시) */}
          <input
            type="number"
            className="cunum"
            min={1}
            max={100000}
            value={spanN}
            aria-label="제한할 기간"
            disabled={how !== "span"}
            onChange={(e) => {
              setHow("span");
              setSpanN(Math.max(1, Number(e.target.value) || 1));
            }}
          />
          <select
            value={spanUnit}
            aria-label="기간 단위"
            disabled={how !== "span"}
            onChange={(e) => {
              setHow("span");
              setSpanUnit(e.target.value);
            }}
          >
            {UNITS.map(([k, name]) => (
              <option key={k} value={k}>
                {name}
              </option>
            ))}
          </select>
          <span className="cusep" />
          {QUICK.map(([n, u, name]) => (
            <button
              type="button"
              key={name}
              className={how === "span" && spanN === n && spanUnit === u ? "pick on" : "pick"}
              onClick={() => {
                setHow("span");
                setSpanN(n);
                setSpanUnit(u);
              }}
            >
              {name}
            </button>
          ))}
          <button
            type="button"
            className={how === "until" ? "pick on" : "pick"}
            aria-pressed={how === "until"}
            onClick={() => setHow("until")}
          >
            날짜로
          </button>
          <button
            type="button"
            className={how === "forever" ? "pick on" : "pick"}
            aria-pressed={how === "forever"}
            onClick={() => setHow("forever")}
          >
            풀 때까지
          </button>
          {how === "until" && (
            <input
              type="datetime-local"
              value={until}
              aria-label="제한이 끝나는 날짜와 시각"
              onChange={(e) => setUntil(e.target.value)}
            />
          )}
        </div>
        <p className="cuwhen">
          제한이 끝나는 때: <b>{spanName}</b>
        </p>
        <button
          type="button"
          className="act danger"
          disabled={!reason.trim() || (how === "until" && !until)}
          onClick={() => setAsking("block")}
        >
          이용 제한
        </button>
      </>
    );
  }

  return (
    <>
      <div className="cstitle">
        <div>
          <h2>{customer.display_name}</h2>
          <p>
            {/* 이름 자리에 로그인 아이디가 오면서, 이 줄은 손님 표시 번호만 보여 준다 (2026-12-24) */}
            {customer.login_id ?? `고객 #${customer.user_id}`} · 가입 {when(customer.created_at)}
          </p>
        </div>
        <div>
          {blocked ? (
            <Chip tone="red">이용 제한</Chip>
          ) : pending ? (
            <Chip tone="amber">제한 검토</Chip>
          ) : (
            <Chip tone="green">이용 중</Chip>
          )}
        </div>
      </div>
      <dl className="cusum">
        <div>
          <dt>상담</dt>
          <dd>{data.consultations.length}건</dd>
        </div>
        <div>
          <dt>결제 견적</dt>
          <dd>{data.quotes.length}건</dd>
        </div>
        <div>
          <dt>누적 결제</dt>
          <dd>{won(spent)}</dd>
        </div>
      </dl>
      <div className="cuctl">
        {control}
        <p className="msg" role="status">
          {message}
        </p>
      </div>

      {/* 이 고객 한 사람을 다른 자리에 넘기거나, 에이전트에 물어본다 (2026-12-28 사용자 지시) */}
      <div className="cusend">
        <button type="button" className="act" disabled={sending} onClick={() => hand("SALES")}>
          판매 관리에 넘기기
        </button>
        <button type="button" className="act" disabled={sending} onClick={() => hand("CENTER")}>
          센터장에 넘기기
        </button>
        <button type="button" className="act go" disabled={sending} onClick={askAgent}>
          {sending ? "에이전트에 넘기는 중…" : "에이전트에게 넘기기"}
        </button>
      </div>

      {/* 고객 쪽지. 다음 상담 때 바로 보인다 (2026-12-28 사용자 요청) */}
      <Fold title="메모" summary={`${data.notes.length}건`}>
        <div className="cunote">
          <input
            value={note}
            maxLength={1000}
            placeholder="이 고객에 대해 남길 말"
            aria-label="고객 메모"
            onChange={(e) => setNote(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && note.trim()) addNote();
            }}
          />
          <button type="button" className="act" disabled={!note.trim()} onClick={addNote}>
            남기기
          </button>
        </div>
        {data.notes.length > 0 && (
          <ul className="culist">
            {data.notes.map((n) => (
              <li key={n.note_id}>
                <div>{n.body}</div>
                <small>
                  {when(n.written_at)} · {n.written_by}
                </small>
              </li>
            ))}
          </ul>
        )}
      </Fold>

      {(data.flags.length > 0 || data.blocks.length > 0) && (
        <Fold
          title="비속어·제한 기록"
          summary={`감지 ${data.flags.length}건 · 제한 ${data.blocks.length}건`}
        >
          <ul className="culist">
            {data.flags.map((f) => (
              <li key={f.flag_id}>
                <div>
                  <Chip tone={FLAG_STATUS[f.status][1]}>{FLAG_STATUS[f.status][0]}</Chip>{" "}
                  <span>“{f.matched_text}”</span>{" "}
                  {(f.status === "OPEN" || f.status === "REQUESTED") && (
                    <button type="button" className="lnk" onClick={() => dismiss(f.flag_id)}>
                      오탐 해제
                    </button>
                  )}
                </div>
                <small>
                  {when(f.created_at)} ·{" "}
                  {f.kind === "MANUAL" ? "직접 남긴 기록" : "가림 처리한 문장"}
                  {f.requested_by_name ? ` · 요청: ${f.requested_by_name}` : ""}
                </small>
              </li>
            ))}
            {data.blocks.map((b) => (
              <li key={`b${b.block_id}`}>
                <div>
                  <Chip tone={b.unblocked_at ? "gray" : "red"}>
                    {b.unblocked_at ? "제한 풀림" : "제한 중"}
                  </Chip>{" "}
                  <span>{b.reason}</span>
                </div>
                <small>
                  {when(b.blocked_at)} · {b.blocked_by_name}
                  {b.unblocked_at ? ` → ${when(b.unblocked_at)} ${b.unblocked_by_name} 해제` : ""}
                </small>
              </li>
            ))}
          </ul>
        </Fold>
      )}

      <Fold
        title="결제 견적"
        summary={data.quotes.length ? `${data.quotes.length}건 · ${won(spent)}` : "없음"}
      >
        {data.quotes.length ? (
          <ul className="culist">
            {data.quotes.map((q) => (
              <li key={q.quote_id}>
                <details>
                  <summary>
                    <b>{typeof q.quote_id === "number" ? `견적 ${q.quote_id}번` : "결제 영수증"}</b>
                    <span>{won(q.total_amount)}</span>
                    <small>
                      {when(q.paid_at)} · 상품 {q.items.length}종
                    </small>
                  </summary>
                  <p className="culine">
                    {q.consultation_type === "FURNITURE"
                      ? "가구"
                      : q.consultation_type === "NEW_BUILD"
                        ? "신규 조립"
                        : "업그레이드"}{" "}
                    · {q.payment_reference}
                  </p>
                  <table className="sltable cuitems">
                    <tbody>
                      {q.items.map((item, i) => (
                        <tr key={i}>
                          <td>{CATEGORY_LABEL[item.category] ?? item.category}</td>
                          <td>{item.name}</td>
                          <td className="r">{item.quantity}개</td>
                          <td className="r">{won(item.unit_price)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </details>
                {typeof q.quote_id === "number" && (
                  <button
                    type="button"
                    className="lnk"
                    onClick={() => go("runs", `?quote=${q.quote_id}`)}
                  >
                    처리 상태 보기
                  </button>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="culine">결제한 견적이 없습니다.</p>
        )}
      </Fold>

      <Fold title="상담 이력" summary={`${data.consultations.length}건`}>
        {/* 긴 목록이라 가장 가까운 20건만 보인다 (2026-12-28) */}
        <ul className="culist">
          {data.consultations.slice(0, 20).map((c) => (
            <li key={c.consultation_id}>
              <div>
                <b>{c.purpose}</b>{" "}
                {/* '진행 중'은 쓰지 않는다: 고객이 끝낼 길이 없어 대부분이 여기 남는다 (2026-12-27) */}
                <Chip tone={c.status === "HANDED_OFF" ? "blue" : "gray"}>
                  {c.status === "IN_PROGRESS"
                    ? "안 끝남"
                    : c.status === "HANDED_OFF"
                      ? "사람 인계"
                      : "완료"}
                </Chip>{" "}
                <small>{when(c.started_at)}</small>
              </div>
              {c.customer_request && <p>“{c.customer_request}”</p>}
              {c.summary && <small>{c.summary}</small>}
              <Talk
                consultationId={c.consultation_id}
                name={customer.display_name}
                onError={onError}
              />
              {/* 이슈 번호를 누르면 상담 이슈 화면에서 바로 처리한다(2026-12-24) */}
              {c.ticket_id && (
                <button
                  type="button"
                  className="lnk"
                  onClick={() => go("issues", `?ticket=${c.ticket_id}`)}
                >
                  이슈 #{c.ticket_id} 처리하기
                </button>
              )}
              {/* 상담 관리 화면에서 이 상담을 바로 연다 (2026-12-28 사용자 요청) */}
              <button
                type="button"
                className="lnk"
                onClick={() => go("issues", `?consultation=${c.consultation_id}`)}
              >
                상담 열기
              </button>
            </li>
          ))}
          {!data.consultations.length && <li>상담 이력이 없습니다.</li>}
        </ul>
        {data.consultations.length > 20 && (
          <p className="culine">그 밖 {data.consultations.length - 20}건</p>
        )}
      </Fold>
    </>
  );
}

// 고객 관리의 큰 탭 세 개 (2026-12-28 사용자 지시).
type Board = "list" | "insight" | "sent" | "blocks";
const BOARDS: [Board, string][] = [
  ["list", "고객 조회"],
  ["insight", "고객 관리"],
  ["sent", "넘긴 이력"],
  ["blocks", "이용 제한 내역"],
];

// 목록 차례. 날짜가 아닌 것도 있어 이름을 그대로 쓴다.
// 한 쪽에 보일 줄 수 (2026-12-28 사용자 지적: 354 줄을 한 번에 보면 너무 길다).
// 사용자가 아래 '출력 수' 로 바꿀 수 있다.
const PAGE_SIZES = [15, 25, 50, 100];

const SORTS: [string, string][] = [
  ["talked", "최근 상담"],
  ["joined", "가입일"],
  ["bought", "최근 구매"],
  ["spent", "구매액"],
  ["orders", "구매 횟수"],
  ["watch", "제한 검토"],
];
// 날짜인지 숫자인지에 따라 오름·내림을 부르는 말이 다르다 (2026-12-28 사용자 지적).
const WAY_NAMES: Record<string, [string, string]> = {
  talked: ["최근부터", "오래된 것부터"],
  joined: ["최근 가입부터", "오래된 가입부터"],
  bought: ["최근 구매부터", "오래된 구매부터"],
  spent: ["많은 것부터", "적은 것부터"],
  orders: ["많은 것부터", "적은 것부터"],
  watch: ["많은 것부터", "적은 것부터"],
};

/** 아이디를 누르면 뜨는 고객 카드 (2026-12-28 사용자 지시). */
function CardPopup({
  userId,
  onClose,
  go,
  toast,
  onError,
  onChanged,
  onAgent,
}: {
  userId: number;
  onClose: () => void;
} & Omit<DetailProps, "userId">) {
  return (
    <div
      className="cuback"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="cucard" role="dialog" aria-modal="true" aria-label="고객 카드">
        {/* 카드를 굴려도 늘 맨 위에 붙어 있어 내용을 덮지 않는다 (2026-12-28) */}
        <div className="cubar">
          <button type="button" className="cuclose" onClick={onClose} aria-label="닫기">
            닫기
          </button>
        </div>
        <Detail
          key={userId}
          userId={userId}
          go={go}
          toast={toast}
          onError={onError}
          onChanged={onChanged}
          onAgent={onAgent}
        />
      </div>
    </div>
  );
}

/** 에이전트가 짚어 주는 명단 (2026-12-28 사용자 요청). */
function InsightBoard({
  onError,
  toast,
  tick,
  onOpen,
  onAgent,
}: {
  onError: (e: unknown) => void;
  toast: (m: string) => void;
  tick: number;
  onOpen: (id: number) => void;
  onAgent: (who: string) => void;
}) {
  const [busy, setBusy] = useState("");
  // 명단 안에서 골라 넘기기 (2026-12-28 사용자 요청). 아무것도 안 고르면 보이는 줄 전부다.
  const [ticked, setTicked] = useState<number[]>([]);
  const { data } = useData(
    () => api.get<CustomerInsight>("/api/admin/customers/insight"),
    [tick],
    onError,
  );
  // 명단을 통째로 다른 자리에 넘긴다 (2026-12-28 사용자 요청)
  // 이 명단에서 지금 넘길 고객. 고른 것이 있으면 그것만, 없으면 보이는 줄 전부.
  const pickOf = (g: InsightGroup) => {
    const mine = g.rows.filter((r) => ticked.includes(r.user_id)).map((r) => r.user_id);
    return mine.length ? mine : g.rows.map((r) => r.user_id);
  };

  const send = async (g: InsightGroup, target: "SALES" | "CENTER") => {
    if (busy) return;
    const ids = pickOf(g);
    setBusy(g.key);
    try {
      await api.post<HandoffRow[]>("/api/admin/customers/handoffs", {
        target,
        title: `${g.title} ${ids.length}명`,
        note: g.why,
        user_ids: ids,
        group_key: g.key,
      });
      toast(
        `${target === "SALES" ? "판매 관리" : "센터장"}에 ${ids.length}명을 넘겼습니다. '넘긴 이력' 에서 봅니다.`,
      );
      setTicked([]);
    } catch (e) {
      onError(e);
    } finally {
      setBusy("");
    }
  };

  // 이 명단을 에이전트 대화창으로 올린다 (2026-12-28 사용자 요청)
  const toAgent = async (g: InsightGroup) => {
    if (busy) return;
    const ids = pickOf(g);
    setBusy(g.key);
    try {
      await api.post<ChatLine[]>("/api/admin/customers/ask", {
        question:
          `'${g.title}' 명단 ${ids.length}명을 보고 있습니다. ${g.why} ` +
          `이 명단에서 먼저 손봐야 할 고객과, 무엇을 해 보면 좋을지 알려 주세요.`,
      });
      onAgent(g.title);
    } catch (e) {
      onError(e);
      toast("AI 가 답하지 못했습니다.");
    } finally {
      setBusy("");
    }
  };
  if (!data) return <p className="empty">불러오는 중…</p>;
  return (
    <div className="cugroups">
      {data.groups.map((g) => (
        // 접힌 채로 연다. 접힌 줄에 몇 명인지 이미 보인다 (2026-12-28 사용자 지시)
        <details className="cufold" key={g.key}>
          <summary>
            <span className="cumark" aria-hidden="true" />
            <b>{g.title}</b>
            <small>
              {g.total}명{g.sum_spent > 0 ? ` · 누적 구매 ${won(g.sum_spent)}` : ""}
            </small>
          </summary>
          <p className="culine">{g.why}</p>
          <div className="cugsend">
            <label className="cugall">
              <input
                type="checkbox"
                checked={g.rows.length > 0 && g.rows.every((r) => ticked.includes(r.user_id))}
                onChange={() => {
                  const ids = g.rows.map((r) => r.user_id);
                  const all = ids.every((id) => ticked.includes(id));
                  setTicked(
                    all
                      ? ticked.filter((id) => !ids.includes(id))
                      : [...new Set([...ticked, ...ids])],
                  );
                }}
              />
              여기 보이는 {g.rows.length}명 모두
            </label>
            <button
              type="button"
              className="act"
              disabled={!g.rows.length || busy === g.key}
              onClick={() => send(g, "SALES")}
            >
              판매 관리에 넘기기
            </button>
            <button
              type="button"
              className="act"
              disabled={!g.rows.length || busy === g.key}
              onClick={() => send(g, "CENTER")}
            >
              센터장에 넘기기
            </button>
            <button
              type="button"
              className="act go"
              disabled={!g.rows.length || busy === g.key}
              onClick={() => toAgent(g)}
            >
              에이전트에게 넘기기
            </button>
          </div>
          <ul className="culist">
            {g.rows.map((r) => (
              <li key={r.user_id}>
                <div>
                  <input
                    type="checkbox"
                    className="cugtick"
                    checked={ticked.includes(r.user_id)}
                    aria-label={`${r.customer} 고르기`}
                    onChange={() =>
                      setTicked(
                        ticked.includes(r.user_id)
                          ? ticked.filter((id) => id !== r.user_id)
                          : [...ticked, r.user_id],
                      )
                    }
                  />{" "}
                  <button type="button" className="lnk" onClick={() => onOpen(r.user_id)}>
                    <b>{r.customer}</b>
                  </button>{" "}
                  <Chip tone={GRADE[r.grade][1]}>{GRADE[r.grade][0]}</Chip>
                  {r.flags > 0 ? <Chip tone="amber">제한 검토 {r.flags}</Chip> : null}
                </div>
                <small>
                  구매 {r.orders}건 · {won(r.spent)} · 상담 {r.consultations}건 ·{" "}
                  {r.last_seen ? `최근 ${when(r.last_seen)}` : "상담 없음"}
                </small>
              </li>
            ))}
            {!g.rows.length && <li>해당하는 고객이 없습니다.</li>}
          </ul>
          {g.total > g.rows.length && <p className="culine">그 밖 {g.total - g.rows.length}명</p>}
        </details>
      ))}
    </div>
  );
}

/** 판매 관리·센터장에 넘긴 이력 (2026-12-28 사용자 요청). */
function SentBoard({
  onError,
  toast,
  tick,
}: {
  onError: (e: unknown) => void;
  toast: (m: string) => void;
  tick: number;
}) {
  const [rows, setRows] = useState<HandoffRow[] | null>(null);
  const { data } = useData(
    () => api.get<HandoffRow[]>("/api/admin/customers/handoffs"),
    [tick],
    onError,
  );
  const shown = rows ?? data;
  const finish = async (id: number) => {
    try {
      setRows(await api.post<HandoffRow[]>(`/api/admin/customers/handoffs/${id}/done`, {}));
      toast("처리했다고 표시했습니다.");
    } catch (e) {
      onError(e);
    }
  };
  if (!shown) return <p className="empty">불러오는 중…</p>;
  if (!shown.length)
    return (
      <p className="empty">
        아직 넘긴 건이 없습니다. 고객 조회에서 고객을 고르면 판매 관리나 센터장에 넘길 수 있습니다.
      </p>
    );
  return (
    <section className="box">
      <table className="cutable cuwide">
        <thead>
          <tr>
            <th>어디로</th>
            <th>무엇</th>
            <th className="r c1">사람</th>
            <th>상태</th>
            <th className="c2">넘긴 날</th>
            <th className="c2">처리</th>
          </tr>
        </thead>
        <tbody>
          {shown.map((h) => (
            <tr key={h.handoff_id}>
              <td>
                <Chip tone={h.target === "SALES" ? "blue" : "amber"}>{h.target_name}</Chip>
              </td>
              <td>
                <b>{h.title}</b>
                {h.note ? <small>{h.note}</small> : null}
              </td>
              <td className="r c1">{h.how_many}명</td>
              <td>
                {h.done_at ? <Chip tone="green">처리됨</Chip> : <Chip tone="red">기다리는 중</Chip>}
              </td>
              <td className="c2">
                {when(h.sent_at)}
                <small>{h.sent_by}</small>
              </td>
              <td className="c2">
                {h.done_at ? (
                  <>
                    {when(h.done_at)}
                    <small>{h.done_by}</small>
                  </>
                ) : (
                  <button type="button" className="lnk" onClick={() => finish(h.handoff_id)}>
                    처리했다고 표시
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

/** 이용 제한 내역 탭 (2026-12-28 사용자 요청). */
function BlockBoard({
  onError,
  tick,
  onOpen,
}: {
  onError: (e: unknown) => void;
  tick: number;
  onOpen: (id: number) => void;
}) {
  const { data } = useData(
    () => api.get<BlockHistoryRow[]>("/api/admin/customers/blocks"),
    [tick],
    onError,
  );
  if (!data) return <p className="empty">불러오는 중…</p>;
  if (!data.length) return <p className="empty">이용을 제한한 기록이 없습니다.</p>;
  return (
    <section className="box">
      <table className="cutable">
        <thead>
          <tr>
            <th>고객</th>
            <th>상태</th>
            <th>사유</th>
            <th className="c2">제한한 날</th>
            <th className="c2">처리</th>
          </tr>
        </thead>
        <tbody>
          {data.map((b) => (
            <tr key={b.block_id}>
              <td>
                <button type="button" className="lnk" onClick={() => onOpen(b.user_id)}>
                  <b>{b.customer}</b>
                </button>
              </td>
              <td>
                <Chip tone={b.unblocked_at ? "gray" : "red"}>
                  {b.unblocked_at ? "제한 풀림" : "제한 중"}
                </Chip>
              </td>
              <td>{b.reason}</td>
              <td className="c2">{when(b.blocked_at)}</td>
              <td className="c2">
                {b.blocked_by_name}
                {b.unblocked_at ? ` → ${when(b.unblocked_at)} ${b.unblocked_by_name} 해제` : ""}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

export function CustomersPage({ tick, go, toast, onError }: PageProps) {
  const [board, setBoard] = useState<Board>("list");
  const [q, setQ] = useState("");
  const [state, setState] = useState<State>("ALL");
  const [flaggedOnly, setFlaggedOnly] = useState(false);
  // 조회 조건 (2026-12-28 사용자 지시)
  const [grade, setGrade] = useState("");
  const [bought, setBought] = useState("");
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const [sort, setSort] = useState("talked");
  const [asc, setAsc] = useState(false);
  const [only, setOnly] = useState("");
  const [page, setPage] = useState(0);
  // 일괄 처리로 고른 고객 (2026-12-28 사용자 요청)
  const [ticked, setTicked] = useState<number[]>([]);
  const [sending, setSending] = useState(false);
  // 고객 카드에서 에이전트 대화창으로 넘어온 고객 (2026-12-28 사용자 지시)
  const [chatTick, setChatTick] = useState(0);
  const [chatAbout, setChatAbout] = useState("");
  const [size, setSize] = useState(25);
  // 아이디를 누르면 뜨는 팝업. 다른 화면에서 ?customer=ID 로도 들어온다.
  const [open, setOpen] = useState<number | null>(
    () => Number(new URLSearchParams(window.location.search).get("customer")) || null,
  );
  const query = new URLSearchParams({
    q,
    status: "",
    grade,
    bought,
    only,
    since,
    until,
    sort,
    asc: String(asc),
  });
  const { data, reload } = useData(
    () => api.get<CustomerRow[]>(`/api/admin/customers?${query}`),
    [tick, q, grade, bought, only, since, until, sort, asc],
    onError,
  );
  // 위 숫자 칸. 고르기와 상관없이 늘 전체 수다 (2026-12-28 사용자 지시).
  const { data: sums } = useData(
    () => api.get<CustomerCounts>("/api/admin/customers/counts"),
    [tick],
    onError,
  );
  const scope = (data ?? []).filter((c) => !flaggedOnly || c.flags > 0);
  const rows = scope.filter((c) => state === "ALL" || c.status === state);
  const count = (k: State) => scope.filter((c) => k === "ALL" || c.status === k).length;
  // 조건이 바뀌면 첫 쪽으로 돌아간다. 줄 수가 줄어 빈 쪽에 남지 않게 한다.
  const pages = Math.max(1, Math.ceil(rows.length / size));
  const at = Math.min(page, pages - 1);
  const shown = rows.slice(at * size, at * size + size);
  const toFirst =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v);
      setPage(0);
    };
  const clear = () => {
    setPage(0);
    setSize(25);
    setOnly("");
    setTicked([]);
    setAsc(false);
    setSort("talked");
    setGrade("");
    setBought("");
    setSince("");
    setUntil("");
    setSort("");
    setState("ALL");
    setFlaggedOnly(false);
    setQ("");
  };
  const narrowed = Boolean(
    grade || bought || only || since || until || flaggedOnly || q || sort !== "talked" || asc,
  );
  // 지금 쪽에 보이는 줄을 한 번에 고르고 푼다 (2026-12-28 사용자 요청).
  const pageIds = shown.map((c) => c.user_id);
  const allTicked = pageIds.length > 0 && pageIds.every((id) => ticked.includes(id));
  const tickPage = () =>
    setTicked(
      allTicked
        ? ticked.filter((id) => !pageIds.includes(id))
        : [...new Set([...ticked, ...pageIds])],
    );
  const send = async (target: "SALES" | "CENTER") => {
    if (!ticked.length || sending) return;
    setSending(true);
    try {
      await api.post<HandoffRow[]>("/api/admin/customers/handoffs", {
        target,
        title: `고객 조회에서 고른 ${ticked.length}명`,
        note: "",
        user_ids: ticked,
      });
      toast(`${target === "SALES" ? "판매 관리" : "센터장"}에 ${ticked.length}명을 넘겼습니다.`);
      setTicked([]);
    } catch (e) {
      onError(e);
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="v17 v2">
      <h1>고객 관리</h1>
      {/* 위 숫자 칸 (2026-12-28 사용자 지시). 상담 관리 화면과 같은 꼴로 맞춘다. */}
      {/* 누르면 그 조건으로 고객 조회가 걸린다 (2026-12-28 사용자 지시) */}
      <div className="kpis">
        {(
          [
            ["전체 고객", sums?.all, "", "", "모든 고객"],
            ["신규 가입", sums?.fresh, "", "fresh", "가입한 지 이레 안"],
            ["우수 고객", sums?.vip, "vip", "", "두 번 이상 산 고객"],
            ["구매 고객", sums?.buyer, "buyer", "", "한 번 이상 산 고객"],
            ["제한 검토", sums?.watch, "", "watch", "비속어 기록이 있음"],
          ] as [string, number | undefined, string, string, string][]
        ).map(([title, n, wantGrade, wantOnly, why]) => {
          const picked = board === "list" && grade === wantGrade && only === wantOnly;
          return (
            <button
              type="button"
              className={picked ? "box kpi on" : "box kpi"}
              key={title}
              aria-pressed={picked}
              onClick={() => {
                setBoard("list");
                setGrade(wantGrade);
                setOnly(wantOnly);
                setBought("");
                setState("ALL");
                setFlaggedOnly(false);
                setPage(0);
              }}
            >
              <h3>{title}</h3>
              <p className="big">{n == null ? "…" : `${n.toLocaleString()}명`}</p>
              <small>{why}</small>
            </button>
          );
        })}
      </div>
      {/* 에이전트는 기능이 하나라 탭 밖에 둔다. 어느 탭에서나 쓴다 (2026-12-28 사용자 지시) */}
      <CustomerChat
        onError={onError}
        toast={toast}
        tick={chatTick}
        about={chatAbout}
        onClearAbout={() => setChatAbout("")}
      />

      <div className="cshead">
        <Seg<Board> label="보는 곳" value={board} onPick={setBoard} options={BOARDS} />
      </div>

      {board === "list" ? (
        <>
          {/* 고객 조회 상자 (2026-12-28 사용자 지시: 쇼핑몰 어드민 상세검색 모양).
              줄마다 '조건 이름 | 값' 으로 맞춰, 한눈에 무엇으로 찾는지 보이게 한다. */}
          <section className="box cubox" aria-label="고객 조회">
            <h3 className="cuboxh">고객 조회</h3>
            <div className="cuwrap">
              <dl className="cuform">
                <dt>검색어</dt>
                <dd>
                  <input
                    type="search"
                    className="wide"
                    placeholder="이름 또는 아이디"
                    aria-label="고객 검색"
                    value={q}
                    onChange={(e) => toFirst(setQ)(e.target.value)}
                  />
                </dd>

                <dt>관리 등급</dt>
                <dd>
                  {[
                    ["", "전체"],
                    ["vip", "우수 고객"],
                    ["buyer", "구매 고객"],
                    ["talker", "상담 고객"],
                    ["blocked", "이용 제한"],
                  ].map(([k, name]) => (
                    <button
                      type="button"
                      key={k}
                      className={grade === k ? "pick on" : "pick"}
                      aria-pressed={grade === k}
                      onClick={() => toFirst(setGrade)(k)}
                    >
                      {name}
                    </button>
                  ))}
                </dd>

                <dt>구매 여부</dt>
                <dd>
                  {[
                    ["", "전체"],
                    ["yes", "구매함"],
                    ["no", "구매 전"],
                  ].map(([k, name]) => (
                    <button
                      type="button"
                      key={k}
                      className={bought === k ? "pick on" : "pick"}
                      aria-pressed={bought === k}
                      onClick={() => toFirst(setBought)(k)}
                    >
                      {name}
                    </button>
                  ))}
                </dd>

                <dt>살펴볼 것</dt>
                <dd>
                  {(
                    [
                      ["", "전체"],
                      ["fresh", "신규 가입"],
                      ["big", "고액 구매"],
                      ["watch", "제한 검토"],
                    ] as [string, string][]
                  ).map(([k, name]) => (
                    <button
                      type="button"
                      key={k}
                      className={only === k ? "pick on" : "pick"}
                      aria-pressed={only === k}
                      onClick={() => toFirst(setOnly)(k)}
                    >
                      {name}
                    </button>
                  ))}
                </dd>

                <dt>이용 상태</dt>
                <dd>
                  {(
                    [
                      ["ALL", `전체 ${count("ALL")}`],
                      ["ACTIVE", `이용 중 ${count("ACTIVE")}`],
                      ["BLOCKED", `이용 제한 ${count("BLOCKED")}`],
                    ] as [State, string][]
                  ).map(([k, name]) => (
                    <button
                      type="button"
                      key={k}
                      className={state === k ? "pick on" : "pick"}
                      aria-pressed={state === k}
                      onClick={() => toFirst(setState)(k)}
                    >
                      {name}
                    </button>
                  ))}
                  <label className="cuflag">
                    <input
                      type="checkbox"
                      checked={flaggedOnly}
                      onChange={(e) => toFirst(setFlaggedOnly)(e.target.checked)}
                    />{" "}
                    제한 검토 대상만
                  </label>
                </dd>

                <dt>가입한 날</dt>
                <dd>
                  <input
                    type="date"
                    value={since}
                    aria-label="가입일 시작"
                    onChange={(e) => toFirst(setSince)(e.target.value)}
                  />
                  <span className="cuto">~</span>
                  <input
                    type="date"
                    value={until}
                    aria-label="가입일 끝"
                    onChange={(e) => toFirst(setUntil)(e.target.value)}
                  />
                  {/* 자주 쓰는 기간은 단추 하나로 (2026-12-28) */}
                  {(
                    [
                      [7, "최근 7일"],
                      [30, "최근 30일"],
                      [90, "최근 90일"],
                    ] as [number, string][]
                  ).map(([days, name]) => (
                    <button
                      type="button"
                      key={days}
                      className="pick"
                      onClick={() => {
                        // 서버 시계·한국 날짜로 센다. PC 시계를 바꿔도 같은 기간이 나온다 (#199)
                        setSince(kstDay(new Date(nowMs() - days * 86400_000)));
                        setUntil("");
                      }}
                    >
                      {name}
                    </button>
                  ))}
                </dd>

                <dt>차례</dt>
                <dd>
                  {SORTS.map(([k, name]) => (
                    <button
                      type="button"
                      key={k}
                      className={sort === k ? "pick on" : "pick"}
                      aria-pressed={sort === k}
                      onClick={() => toFirst(setSort)(k)}
                    >
                      {name}
                    </button>
                  ))}
                  <span className="cusep" />
                  {/* 오름·내림은 무엇으로 줄 세우느냐에 따라 부르는 말이 다르다 */}
                  <button
                    type="button"
                    className={!asc ? "pick on" : "pick"}
                    aria-pressed={!asc}
                    onClick={() => {
                      setAsc(false);
                      setPage(0);
                    }}
                  >
                    {WAY_NAMES[sort]?.[0] ?? "내림차순"}
                  </button>
                  <button
                    type="button"
                    className={asc ? "pick on" : "pick"}
                    aria-pressed={asc}
                    onClick={() => {
                      setAsc(true);
                      setPage(0);
                    }}
                  >
                    {WAY_NAMES[sort]?.[1] ?? "오름차순"}
                  </button>
                </dd>
              </dl>
              {/* 조건을 바꾸면 곧바로 다시 찾는다. 이 단추는 첫 쪽으로 되돌린다. */}
              <button type="button" className="cugo" onClick={() => setPage(0)}>
                검색
              </button>
            </div>
            <div className="cuacts">
              총 <b>{rows.length.toLocaleString()}명</b> · {at + 1}/{pages} 쪽
              <label className="cusize">
                출력 수
                <select
                  value={size}
                  onChange={(e) => {
                    setSize(Number(e.target.value));
                    setPage(0);
                  }}
                >
                  {PAGE_SIZES.map((n) => (
                    <option value={n} key={n}>
                      {n}
                    </option>
                  ))}
                </select>
              </label>
              {narrowed && (
                <button type="button" className="act" onClick={clear}>
                  조건 지우기
                </button>
              )}
            </div>
          </section>
          {/* 고른 고객을 한 번에 넘긴다 (2026-12-28 사용자 요청) */}
          {ticked.length > 0 && (
            <div className="cubulk" role="status">
              <b>{ticked.length}명</b> 골랐습니다
              <button type="button" disabled={sending} onClick={() => send("SALES")}>
                판매 관리에 넘기기
              </button>
              <button type="button" disabled={sending} onClick={() => send("CENTER")}>
                센터장에 넘기기
              </button>
              <button type="button" className="off" onClick={() => setTicked([])}>
                고르기 풀기
              </button>
            </div>
          )}
          <section className="box" aria-label="고객 목록">
            {/* cuwide: 목록이 화면 전체 폭을 쓰므로 좁아도 칸을 숨기지 않는다 (2026-12-28) */}
            <table className="cutable cuwide">
              <thead>
                <tr>
                  <th className="tick">
                    <input
                      type="checkbox"
                      checked={allTicked}
                      aria-label="이 쪽 모두 고르기"
                      onChange={tickPage}
                    />
                  </th>
                  <th>고객</th>
                  <th>등급</th>
                  <th className="r c1">상담</th>
                  <th className="r c1">구매</th>
                  <th className="r">누적 구매</th>
                  <th className="c2">가입</th>
                  <th className="c2">최근 상담</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((c) => (
                  // 등급에 따라 줄에 옅은 색을 깐다 (2026-12-28 사용자 요청)
                  <tr
                    key={c.user_id}
                    data-n={c.user_id}
                    className={`g-${c.grade}${ticked.includes(c.user_id) ? " ticked" : ""}`}
                  >
                    <td className="tick">
                      <input
                        type="checkbox"
                        checked={ticked.includes(c.user_id)}
                        aria-label={`${c.display_name} 고르기`}
                        onChange={() =>
                          setTicked(
                            ticked.includes(c.user_id)
                              ? ticked.filter((id) => id !== c.user_id)
                              : [...ticked, c.user_id],
                          )
                        }
                      />
                    </td>
                    <td>
                      {/* 아이디를 누르면 팝업으로 고객 카드를 연다 (2026-12-28 사용자 지시) */}
                      <button type="button" className="culink" onClick={() => setOpen(c.user_id)}>
                        <b>{c.display_name}</b>
                        <small>{c.login_id}</small>
                      </button>
                    </td>
                    <td>{rowBadge(c)}</td>
                    <td className="r c1">{c.consultations}</td>
                    <td className="r c1">{c.quotes}</td>
                    <td className="r">{won(c.spent)}</td>
                    <td className="c2">{when(c.created_at)}</td>
                    <td className="c2">{when(c.last_seen)}</td>
                  </tr>
                ))}
                {!rows.length && (
                  <tr>
                    <td colSpan={8} className="empty">
                      {data ? "조건에 맞는 고객이 없습니다." : "불러오는 중…"}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
            {/* 쪽 나누기 (2026-12-28 사용자 지적) */}
            {pages > 1 && (
              <div className="cupage">
                <button type="button" disabled={at === 0} onClick={() => setPage(at - 1)}>
                  이전
                </button>
                <span>
                  {(at * size + 1).toLocaleString()}–
                  {Math.min((at + 1) * size, rows.length).toLocaleString()} /{" "}
                  {rows.length.toLocaleString()}명 · {pages}쪽 중 {at + 1}쪽
                </span>
                <button type="button" disabled={at >= pages - 1} onClick={() => setPage(at + 1)}>
                  다음
                </button>
              </div>
            )}
          </section>
        </>
      ) : board === "insight" ? (
        <InsightBoard
          onError={onError}
          toast={toast}
          tick={tick}
          onOpen={setOpen}
          onAgent={(who) => {
            setChatAbout(who);
            setChatTick((n) => n + 1);
            toast(`'${who}' 명단을 에이전트 대화창으로 올렸습니다.`);
            requestAnimationFrame(() =>
              document.querySelector(".cuchat")?.scrollIntoView({ block: "start" }),
            );
          }}
        />
      ) : board === "sent" ? (
        <SentBoard onError={onError} toast={toast} tick={tick} />
      ) : (
        <BlockBoard onError={onError} tick={tick} onOpen={setOpen} />
      )}

      {open !== null && (
        <CardPopup
          userId={open}
          onClose={() => setOpen(null)}
          go={go}
          toast={toast}
          onError={onError}
          onChanged={reload}
          onAgent={(who) => {
            // 카드를 닫고, 그 고객 이야기를 위 대화창으로 옮긴다 (2026-12-28 사용자 지시)
            setOpen(null);
            setChatAbout(who);
            setChatTick((n) => n + 1);
            toast(`${who} 고객을 에이전트 대화창으로 옮겼습니다.`);
            requestAnimationFrame(() =>
              document.querySelector(".cuchat")?.scrollIntoView({ block: "start" }),
            );
          }}
        />
      )}
    </div>
  );
}
