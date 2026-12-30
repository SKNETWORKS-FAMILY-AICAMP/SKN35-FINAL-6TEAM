// 센터장 채팅에서 사람이 결정하는 일 한 건(발주 승인 · 보류 견적 · 고객 차단 확인 · 이용 정지)의 내용과 버튼.
// 결정은 기존 API(발주 승인·반려 / 재처리 / 차단·감지 해제)를 그대로 부른다.
import { Say } from "../ui";
import { useState } from "react";
import type { PageProps } from "../AdminApp";
import { api } from "../api";
import { Chip } from "./v2";
import { deptText, PART, won } from "../format";
import {
  AGENT_ACTION,
  ledger,
  orderQty,
  PO_STATUS,
  type ApprovalItem,
  type LedgerStock,
} from "../ledger";
import { readable, STEP_RESULT, type RunDetail } from "../runData";
import type { Message } from "../types";
import { useData } from "../useData";

const AGENT_ROLE: Record<string, string> = {
  center: "센터장",
  consult: "고객 관리",
  sales: "판매 관리",
  stock: "재고 관리",
  docs: "운영 관리",
};

export function Steps({ steps }: { steps: RunDetail["steps"] }) {
  const shown = steps.filter((s) => s.reason);
  if (!shown.length) return <p className="slsub">기록된 단계가 없습니다.</p>;
  return (
    <ol className="steps">
      {shown.map((s) => {
        const [text, tone] = STEP_RESULT[s.status] ?? [s.status, "gray" as const];
        return (
          <li key={s.step_id}>
            <b>{deptText(s.role)}</b>
            <span>{readable(s.reason)}</span>
            <Chip tone={tone}>{text}</Chip>
          </li>
        );
      })}
    </ol>
  );
}

interface Action {
  label: string;
  cls: string;
  ask: string;
  needNote?: boolean;
  run: (note: string) => Promise<unknown>;
  /** 끝났을 때 문구. 실제 결과가 돌아오면 run이 그 문구를 돌려준다 */
  done: string;
}

// 결정 영역: 메모 → 버튼 → 확정 한 번 더. 시안과 같은 순서.
export function Decide({
  noteLabel,
  actions,
  onDone,
  onError,
}: {
  noteLabel: string | null;
  actions: Action[];
  onDone: (message: string) => void;
  onError: (error: unknown) => void;
}) {
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [asking, setAsking] = useState<Action | null>(null);
  const [busy, setBusy] = useState(false);

  function pick(action: Action) {
    if (action.needNote && !note.trim()) {
      setError("차단 사유를 입력해 주세요.");
      setAsking(null);
      return;
    }
    setError("");
    setAsking(action);
  }

  async function confirm() {
    if (!asking) return;
    setBusy(true);
    try {
      const outcome = await asking.run(note.trim());
      onDone(typeof outcome === "string" ? outcome : asking.done);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "처리하지 못했습니다.");
      onError(failure);
      setAsking(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="decide">
      {noteLabel && (
        <>
          <h3>
            <label htmlFor="appr-note">{noteLabel}</label>
          </h3>
          <textarea
            id="appr-note"
            maxLength={300}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </>
      )}
      <p className="err" role="alert">
        {error}
      </p>
      <div className="acts">
        {actions.map((a) => (
          <button key={a.label} type="button" className={`act ${a.cls}`} onClick={() => pick(a)}>
            {a.label}
          </button>
        ))}
      </div>
      {asking && (
        <div className="confirm">
          <b>{asking.label}</b>
          <p>
            <Say>{asking.ask}</Say>
          </p>
          <div className="acts">
            <button
              type="button"
              className={`act ${asking.cls || "go"}`}
              disabled={busy}
              onClick={confirm}
            >
              {busy ? "처리 중…" : `${asking.label} 확정`}
            </button>
            <button type="button" className="act" disabled={busy} onClick={() => setAsking(null)}>
              취소
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function PoDetail({
  item,
  isAdmin,
  tick,
  refresh,
  toast,
  onError,
}: { item: ApprovalItem; isAdmin: boolean } & Pick<
  PageProps,
  "tick" | "refresh" | "toast" | "onError"
>) {
  const run = useData(
    () => api.get<RunDetail>(`/api/admin/work/runs/${item.run_id}`),
    [item.run_id, tick],
    onError,
  );
  const stock = useData(() => ledger.stock(), [tick], onError);
  const lines = item.lines ?? [];
  const byPart = new Map<number, LedgerStock>((stock.data ?? []).map((s) => [s.part_id, s]));
  const short = lines.filter(
    (l) =>
      byPart.has(l.part_id) && byPart.get(l.part_id)!.on_hand < byPart.get(l.part_id)!.safety_stock,
  );
  const note = run.data?.steps.find((s) => s.kind === "APPROVAL" && s.status !== "WAITING")?.reason;
  const act = (approve: boolean): Action => ({
    label: approve ? "발주 승인" : "반려",
    cls: approve ? "go" : "",
    ask: approve
      ? "발주서를 확정합니다. 외부로 보내지 않으며, 재고 수량도 늘지 않습니다."
      : "발주서 초안을 반려합니다. 이미 반영한 판매 차감은 되돌리지 않습니다.",
    run: (memo) => ledger.decide(item.run_id!, approve, memo),
    done: approve ? "발주를 확정했습니다." : "발주 초안을 반려했습니다.",
  });
  return (
    <>
      <div className="body">
        {short.length > 0 ? (
          <p className="why">
            {short
              .map(
                (l) =>
                  `${l.name}: 재고가 ${byPart.get(l.part_id)!.on_hand}개로 안전재고 ${byPart.get(l.part_id)!.safety_stock}개보다 적습니다.`,
              )
              .join(" ")}
          </p>
        ) : (
          <p className="why">재고가 안전재고보다 모자라 발주서 초안이 만들어졌습니다.</p>
        )}
        <h3>발주서 초안</h3>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>{PART}</th>
                <th className="r">현재고</th>
                <th className="r">안전재고</th>
                <th className="r">발주 수량</th>
                <th>단가·합계</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((l) => {
                const s = byPart.get(l.part_id);
                return (
                  <tr key={l.part_id}>
                    <td>{l.name}</td>
                    <td className="r">{s ? s.on_hand : "-"}</td>
                    <td className="r">{l.safety_stock ?? "-"}</td>
                    <td className="r">
                      <b>{l.quantity}</b>
                    </td>
                    <td>{l.unit_price === null ? "비움 (원가 자료 없음)" : won(l.unit_price)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <details>
          <summary>수량을 정한 방법</summary>
          <p>
            <Say>
              발주 단위와 부족분(안전재고 − 판매 차감 뒤 재고) 중 큰 값입니다. 발주 단위·안전재고는
              시연용 설정값입니다.
              {lines.length === 1 && byPart.has(lines[0].part_id)
                ? ` 지금 값으로 다시 계산하면 ${orderQty(byPart.get(lines[0].part_id)!)}개입니다.`
                : ""}
            </Say>
          </p>
        </details>
        <div className="acts">
          <button type="button" className="act" disabled>
            발주서 파일 내려받기
          </button>
          <small>내려받기 기능은 아직 없습니다.</small>
        </div>
        <h3>처리 과정</h3>
        {run.data ? <Steps steps={run.data.steps} /> : <p className="slsub">불러오는 중…</p>}
        <details>
          <summary>센터장 검토와 조회 근거</summary>
          <p>
            <Say>
              센터장은 각 담당이 낸 값을 저장된 조회 결과로 다시 계산해 비교합니다. AI 판단이나 사람
              승인이 아닌 규칙 검사입니다. 조회 근거는 실행 기록에서 볼 수 있습니다.
            </Say>
          </p>
        </details>
        {!item.open && (
          <>
            <h3>처리 결과</h3>
            <p>
              관리자 · {PO_STATUS[item.status]?.[0] ?? item.status}
              {note ? ` · 메모: ${note}` : ""}
            </p>
          </>
        )}
      </div>
      {item.open &&
        (isAdmin ? (
          <div className="body">
            <Decide
              noteLabel="메모 (선택, 300자까지)"
              actions={[act(true), act(false)]}
              onError={onError}
              onDone={(m) => {
                toast(m);
                refresh();
              }}
            />
          </div>
        ) : (
          <div className="body">
            <p className="slsub">이 계정으로는 발주를 승인하거나 반려할 수 없습니다.</p>
          </div>
        ))}
    </>
  );
}

const RETRY_RESULT: Record<string, string> = {
  COMPLETED: "다시 처리해 재고 반영까지 마쳤습니다.",
  WAITING_APPROVAL: `다시 처리했고, 부족한 ${PART}의 발주 승인이 필요합니다.`,
  ESCALATED: "다시 처리했지만 같은 단계에서 또 멈췄습니다.",
  FAILED: "다시 처리했지만 실행에 실패했습니다.",
};

/** 재고에 없는 상품을 그 자리에서 등록한다. 수량은 실제로 센 값을 사람이 적는다 */
function RegisterStock({
  part,
  onDone,
  onError,
}: {
  part: RunDetail["unregistered"][number];
  onDone: () => void;
  onError: (error: unknown) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const FIELDS = [
    ["initial", "지금 있는 수량", 0],
    ["safety_stock", "부족하다고 볼 기준", 0],
    ["order_qty", "한 번에 발주할 수량", 1],
  ] as const;
  return (
    <form
      className="regstock"
      onSubmit={async (e) => {
        e.preventDefault();
        const form = new FormData(e.currentTarget);
        const value = (name: string) => Number(form.get(name));
        setBusy(true);
        setError("");
        try {
          await ledger.registerStock({
            part_id: part.part_id,
            initial: value("initial"),
            safety_stock: value("safety_stock"),
            order_qty: value("order_qty"),
          });
          onDone();
        } catch (failure) {
          setError(failure instanceof Error ? failure.message : "등록하지 못했습니다.");
          onError(failure);
        } finally {
          setBusy(false);
        }
      }}
    >
      <b>{part.name}</b>
      <small>이 견적에 {part.quantity}개가 필요합니다.</small>
      <div className="fields">
        {FIELDS.map(([name, label, min]) => (
          <label key={name}>
            {label}
            <input name={name} type="number" min={min} max={100000} step={1} required />
          </label>
        ))}
        <button type="submit" className="act go" disabled={busy}>
          재고에 등록
        </button>
      </div>
      {error && (
        <p className="err" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}

function HoldDetail({
  item,
  isAdmin,
  go,
  tick,
  refresh,
  toast,
  onError,
}: { item: ApprovalItem; isAdmin: boolean } & Pick<
  PageProps,
  "go" | "tick" | "refresh" | "toast" | "onError"
>) {
  const run = useData(
    () => api.get<RunDetail>(`/api/admin/work/runs/${item.run_id}`),
    [item.run_id, tick],
    onError,
  );
  const quote = useData(
    () => (item.quote_id ? ledger.quote(item.quote_id) : Promise.resolve(null)),
    [item.quote_id, tick],
    onError,
  );
  const [added, setAdded] = useState(false);
  const missing = (isAdmin && run.data?.unregistered) || [];
  const diff = quote.data ? quote.data.total_amount - quote.data.items_total : 0;
  const retry: Action = {
    label: "다시 처리",
    cls: "go",
    ask: "처음부터 다시 검사합니다. 원인이 그대로면 다시 보류됩니다.",
    run: async () => {
      const { status } = await ledger.reprocess(item.quote_id!);
      return RETRY_RESULT[status];
    },
    done: "다시 처리를 요청했습니다.",
  };
  return (
    <>
      <div className="body">
        {missing.map((part) => (
          <RegisterStock
            key={part.part_id}
            part={part}
            onError={onError}
            onDone={() => {
              setAdded(true);
              void run.reload();
            }}
          />
        ))}
        {added && !missing.length && (
          <p className="why">
            <Say>재고 등록을 마쳤습니다. 이제 아래에서 다시 처리하시면 됩니다.</Say>
          </p>
        )}
        {quote.data && quote.data.total_amount !== quote.data.items_total && (
          <>
            <h3>비교</h3>
            <div className="scroll">
              <table>
                <tbody>
                  <tr>
                    <th>견적 합계</th>
                    <td className="r">{won(quote.data.total_amount)}</td>
                  </tr>
                  <tr>
                    <th>품목 합계</th>
                    <td className="r">{won(quote.data.items_total)}</td>
                  </tr>
                  <tr>
                    <th>차이</th>
                    <td className="r">
                      <b>{won(Math.abs(diff))}</b>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </>
        )}
        <details className="process">
          <summary>처리 과정 보기</summary>
          {run.data ? <Steps steps={run.data.steps} /> : <p className="slsub">불러오는 중…</p>}
        </details>
        <div className="acts">
          {item.quote_id && (
            <button
              type="button"
              className="act"
              onClick={() => go("quotes", `?quote=${item.quote_id}`)}
            >
              견적 보기
            </button>
          )}
          <button
            type="button"
            className="act"
            onClick={() => go("runs", `?quote=${item.quote_id}`)}
          >
            실행 기록 보기
          </button>
        </div>
      </div>
      {isAdmin && item.quote_id ? (
        <div className="body">
          <Decide
            noteLabel={null}
            actions={[retry]}
            onError={onError}
            onDone={(m) => {
              toast(m);
              refresh();
            }}
          />
        </div>
      ) : (
        <div className="body">
          <p className="slsub">이 계정으로는 다시 처리할 수 없습니다.</p>
        </div>
      )}
    </>
  );
}

function BlockDetail({
  item,
  isAdmin,
  go,
  refresh,
  toast,
  onError,
}: { item: ApprovalItem; isAdmin: boolean } & Pick<
  PageProps,
  "go" | "refresh" | "toast" | "onError"
>) {
  const talk = useData(
    () =>
      item.consultation_id
        ? api.get<Message[]>(`/api/admin/consultations/${item.consultation_id}/messages`)
        : Promise.resolve([] as Message[]),
    [item.consultation_id],
    onError,
  );
  const userId = item.user_id!;
  const actions: Action[] = isAdmin
    ? [
        {
          label: "고객 차단",
          cls: "danger",
          needNote: true,
          ask: "이 고객을 차단합니다. 나중에 고객 정보 화면에서 해제할 수 있습니다.",
          run: (why) => ledger.block(userId, why),
          done: "고객을 차단했습니다.",
        },
        {
          label: "감지 해제",
          cls: "",
          ask: "문제가 아닌 것으로 처리합니다. 고객은 차단하지 않습니다.",
          run: () => ledger.dismiss(item.flag_id!),
          done: "감지를 해제했습니다.",
        },
      ]
    : item.status === "OPEN"
      ? [
          {
            label: "차단 요청",
            cls: "danger",
            needNote: true,
            ask: "관리자에게 차단을 요청합니다. 차단은 관리자가 정합니다.",
            run: (why) => ledger.requestBlock(userId, why),
            done: "차단을 요청했습니다.",
          },
        ]
      : [];
  return (
    <>
      <div className="body">
        <p className="why bad">
          상담에서{" "}
          {item.flag_kind === "MANUAL" ? "사용자가 차단을 요청했습니다" : "비속어가 감지됐습니다"}.
          차단할지는 사람이 정합니다.
        </p>
        <h3>감지된 내용</h3>
        <div className="scroll">
          <table>
            <tbody>
              <tr>
                <th>고객</th>
                <td>
                  <button
                    type="button"
                    className="lnk"
                    onClick={() => go("customers", `?customer=${userId}`)}
                  >
                    {item.customer}
                  </button>
                </td>
              </tr>
              <tr>
                <th>문장</th>
                <td>
                  {item.matched_text
                    ? `"${item.matched_text}" (가림 처리된 문장)`
                    : "기록된 문장이 없습니다."}
                </td>
              </tr>
              {item.requested_by_name && (
                <tr>
                  <th>요청한 사용자</th>
                  <td>{item.requested_by_name}</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        {item.consultation_id ? (
          <details>
            <summary>상담 앞뒤 내용 보기</summary>
            <p>
              {(talk.data ?? []).map((m) => (
                <span key={m.message_id}>
                  {m.role === "user" ? item.customer : "AI 상담"}: {m.content}
                  <br />
                </span>
              ))}
              {talk.data && !talk.data.length && "저장된 대화가 없습니다."}
              {!talk.data && "불러오는 중…"}
            </p>
          </details>
        ) : (
          <p className="slsub">연결된 상담이 없습니다.</p>
        )}
        {!item.open && (
          <>
            <h3>처리 결과</h3>
            <p>{item.status === "BLOCKED" ? "고객을 차단했습니다." : "감지를 해제했습니다."}</p>
          </>
        )}
      </div>
      {item.open &&
        (actions.length ? (
          <div className="body">
            <Decide
              noteLabel="차단 사유 (차단할 때 필수)"
              actions={actions}
              onError={onError}
              onDone={(m) => {
                toast(m);
                refresh();
              }}
            />
          </div>
        ) : (
          <div className="body">
            <p className="slsub">
              <Say>이미 차단 요청이 접수됐습니다. 결정은 관리자가 합니다.</Say>
            </p>
          </div>
        ))}
    </>
  );
}

// 5역할 에이전트 승인 건: 이용 정지는 관리자가 시간을 정해 승인할 때만 건다(12-11 결정, 자동·영구 없음).
function AgentDetail({
  item,
  isAdmin,
  refresh,
  toast,
  onError,
}: {
  item: ApprovalItem;
  isAdmin: boolean;
  refresh: () => void;
  toast: (message: string) => void;
  onError: (error: unknown) => void;
}) {
  const [minutes, setMinutes] = useState("");
  const suspension = item.action === "TEMPORARY_SUSPENSION";
  const actions: Action[] = [
    {
      label: suspension ? "이용 정지 승인" : "승인",
      cls: "go",
      ask: suspension
        ? `고객 ${item.customer}을(를) ${minutes || "?"}분 동안 이용 정지합니다.`
        : "이 일을 승인합니다.",
      run: () => {
        const value = Number(minutes);
        if (suspension && !(value > 0)) {
          return Promise.reject(new Error("정지 시간을 분 단위로 입력해 주세요."));
        }
        return ledger.agentDecide(item.approval_id!, true, suspension ? value : null);
      },
      done: suspension ? "이용 정지를 승인했습니다." : "승인했습니다.",
    },
    {
      label: "반려",
      cls: "",
      ask: suspension ? "정지하지 않고 후보에서 내립니다." : "이 일을 반려합니다.",
      run: () => ledger.agentDecide(item.approval_id!, false, null),
      done: "반려했습니다.",
    },
  ];
  return (
    <>
      <div className="body">
        <h3>무슨 일인가요</h3>
        {suspension ? (
          <p>
            <Say>
              고객 <b>{item.customer}</b>의 상담이 욕설로 {item.terminated_consultations ?? "?"}번
              멈췄습니다. 정지할지, 얼마나 정지할지는 관리자가 정합니다.
            </Say>
          </p>
        ) : (
          <p>{AGENT_ACTION[item.action ?? ""] ?? item.action} 건입니다.</p>
        )}
        <p className="slsub">
          올린 역할: {AGENT_ROLE[item.role ?? ""] ?? item.role} · 정지한 뒤에는 처리 이력에서 되돌릴
          수 있습니다.
        </p>
      </div>
      {item.open &&
        (isAdmin ? (
          <div className="body">
            {suspension && (
              <p>
                <label>
                  정지 시간(분){" "}
                  <input
                    type="number"
                    min={1}
                    placeholder="예: 4320 = 3일"
                    value={minutes}
                    onChange={(e) => setMinutes(e.target.value)}
                  />
                </label>
              </p>
            )}
            <Decide
              noteLabel={null}
              actions={actions}
              onError={onError}
              onDone={(m) => {
                toast(m);
                refresh();
              }}
            />
          </div>
        ) : (
          <div className="body">
            <p className="slsub">결정은 관리자가 합니다.</p>
          </div>
        ))}
    </>
  );
}

/** 승인 건 하나의 내용과 결정 버튼. 센터장 채팅에서 쓴다. */
export function ApprovalDetail(
  props: { item: ApprovalItem; isAdmin: boolean } & Pick<
    PageProps,
    "go" | "tick" | "refresh" | "toast" | "onError"
  >,
) {
  if (props.item.kind === "po") return <PoDetail {...props} />;
  if (props.item.kind === "hold") return <HoldDetail {...props} />;
  if (props.item.kind === "agent") return <AgentDetail {...props} />;
  return <BlockDetail {...props} />;
}
