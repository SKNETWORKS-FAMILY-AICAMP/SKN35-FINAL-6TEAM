// 작업 로그(2026-12-30 사용자 지시로 '실행 기록'을 바꿨다).
// 첫 탭 = 어드민에서 일어난 모든 일을 날짜로 보는 곳(admin_events).
// 둘째 탭 = 발주·재고 절차 하나를 단계까지 펼쳐 보는 곳(옛 실행 기록).
// PC 하드웨어와 인테리어는 DB 가 따로라, 지금 보고 있는 쪽 기록만 나온다. 보기 전용.
import { CenterBar, More, type AskFn, type Topic } from "../components/AgentBar";
import { now } from "../clock";
import { Say } from "../ui";
import { useState, type ReactNode } from "react";
import type { PageProps } from "../AdminApp";
import { api } from "../api";
import { Chip, Seg } from "../components/v2";
import { deptText, when } from "../format";
import { kstDay, type WorkRun } from "../homeData";
import {
  FORM_NAME,
  matchRun,
  OUTPUT_STATUS,
  quoteNo,
  runSummary,
  runTitle,
  RUN_STATUS,
  STEP_KIND,
  STEP_RESULT,
  TOOL_NAME,
  type RunDetail,
  type Tone,
} from "../runData";
import { useData } from "../useData";

type Pane = "steps" | "requests" | "tools" | "outputs";

const statusChip = (map: Record<string, [string, Tone]>, key: string) => {
  const [text, tone] = map[key] ?? [key, "gray"];
  return <Chip tone={tone}>{text}</Chip>;
};

function Raw({ label, value }: { label: string; value: unknown }) {
  if (value === null || value === undefined) return null;
  return (
    <details>
      <summary>{label}</summary>
      <pre className="json">{JSON.stringify(value, null, 1)}</pre>
    </details>
  );
}

function Table({
  head,
  children,
  empty,
}: {
  head: string[];
  children: ReactNode[];
  empty: string;
}) {
  if (!children.length) return <p className="slsub">{empty}</p>;
  return (
    <div className="slscroll">
      <table className="sltable rntable">
        <thead>
          <tr>
            {head.map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

function RunView({ id, tick, onError }: { id: number } & Pick<PageProps, "tick" | "onError">) {
  const [pane, setPane] = useState<Pane>("steps");
  const { data } = useData(
    () => api.get<RunDetail>(`/api/admin/work/runs/${id}`),
    [id, tick],
    onError,
  );
  if (!data || data.run.run_id !== id) return <p className="slsub">불러오는 중…</p>;
  const { run, steps, requests, tool_runs: tools, outputs } = data;
  const quote = quoteNo(run.source_ref);
  return (
    <>
      <div className="cstitle">
        <div>
          <h2>
            실행 #{run.run_id} · {runTitle(run.procedure)}
          </h2>
          <p>
            절차 {run.procedure} · {quote ? `견적 ${quote}번` : run.source_ref} · 시작{" "}
            {when(run.created_at)}
          </p>
        </div>
        <div>{statusChip(RUN_STATUS, run.status)}</div>
      </div>
      <p className={`rnsum${run.status === "ESCALATED" || run.status === "FAILED" ? " bad" : ""}`}>
        {runSummary(run.status, steps)}
      </p>
      <div className="slhead">
        <Seg<Pane>
          label="기록 종류"
          value={pane}
          onPick={setPane}
          options={[
            ["steps", `단계 ${steps.length}`],
            ["requests", `담당 요청 ${requests.length}`],
            ["tools", `조회 근거 ${tools.length}`],
            ["outputs", `만든 서류 ${outputs.length}`],
          ]}
        />
      </div>
      {pane === "steps" && (
        <Table head={["#", "담당", "종류", "결과", "내용", "시각"]} empty="단계 기록이 없습니다.">
          {steps.map((s) => (
            <tr key={s.step_id}>
              <td>{s.seq}</td>
              <td>{deptText(s.role)}</td>
              <td>{STEP_KIND[s.kind] ?? s.kind}</td>
              <td>{statusChip(STEP_RESULT, s.status)}</td>
              <td className="wrap">
                {s.reason || "-"}
                {s.attempt > 1 ? ` (${s.attempt}번째 시도)` : ""}
                <Raw label="받은 값" value={s.input} />
                <Raw label="돌려준 값" value={s.output} />
              </td>
              <td>{when(s.created_at)}</td>
            </tr>
          ))}
        </Table>
      )}
      {pane === "requests" && (
        <Table
          head={["받은 담당", "요청", "결과", "주고받은 값"]}
          empty="담당에게 요청한 것이 없는 실행입니다."
        >
          {requests.map((r) => (
            <tr key={r.request_id}>
              <td>{deptText(r.to_role)}</td>
              <td className="wrap">
                {FORM_NAME[r.form_id] ?? r.form_id}
                <small> {deptText(r.from_role)}의 요청</small>
              </td>
              <td>{statusChip(STEP_RESULT, r.status)}</td>
              <td className="wrap">
                <Raw label="요청" value={r.request} />
                <Raw label="답" value={r.response} />
              </td>
            </tr>
          ))}
        </Table>
      )}
      {pane === "tools" && (
        <Table head={["#", "조회", "결과"]} empty="조회 기록이 없는 실행입니다.">
          {tools.map((t, i) => (
            <tr key={t.tool_run_id}>
              <td>{i + 1}</td>
              <td>{TOOL_NAME[t.tool] ?? t.tool}</td>
              <td className="wrap">
                {t.ok ? "성공" : `실패: ${t.error ?? ""}`}
                <Raw label="조회 조건" value={t.params} />
                <Raw label="저장된 조회 결과" value={t.result} />
              </td>
            </tr>
          ))}
        </Table>
      )}
      {pane === "outputs" &&
        (outputs.length ? (
          <>
            {outputs.map((o) => (
              <div key={o.output_id} className="slsub">
                <b>
                  {o.file_name} · 버전 {o.version}
                </b>{" "}
                {statusChip(OUTPUT_STATUS, o.status)}
                <pre className="json">
                  {Array.isArray(o.lines)
                    ? o.lines
                        .map((line) => (typeof line === "string" ? line : JSON.stringify(line)))
                        .join("\n")
                    : JSON.stringify(o.lines, null, 1)}
                </pre>
              </div>
            ))}
            <p className="slsub">파일 내려받기와 발송 기능은 없습니다.</p>
          </>
        ) : (
          <p className="slsub">만든 서류가 없습니다.</p>
        ))}
    </>
  );
}

/** 작업 종류를 사람 말로 (admin_events.type) */
const LOG_LABEL: Record<string, [string, Tone]> = {
  "consultation.started": ["상담 시작", "blue"],
  "consultation.ended": ["상담 종료", "gray"],
  "handoff.created": ["사람에게 넘김", "amber"],
  "ticket.created": ["이슈 접수", "amber"],
  "ticket.classified": ["이슈 분류", "blue"],
  "ticket.updated": ["이슈 처리", "green"],
  "abuse.flagged": ["욕설 표시", "red"],
  "abuse.dismissed": ["욕설 해제", "gray"],
  "abuse.reviewed": ["감지 재검수", "gray"],
  "quote.paid": ["결제", "green"],
  "customer.blocked": ["고객 차단", "red"],
  "customer.unblocked": ["차단 해제", "gray"],
  "document.indexed": ["문서 등록", "blue"],
  "policy.updated": ["정책 변경", "amber"],
  "staff.updated": ["직원 변경", "amber"],
  "center.briefing": ["센터장 브리핑", "gray"],
  "stock.registered": ["재고 등록", "green"],
  "stock.updated": ["재고 기준 수정", "blue"],
  "stock.paused": ["판매 중지·재개", "amber"],
  "stock.received": ["발주 입고", "green"],
  "stock.rejected": ["입고 반려", "red"],
  "stock.dropped": ["재고 관리 해제", "gray"],
};
const DAYS: [number, string][] = [
  [1, "오늘"],
  [7, "7일"],
  [30, "30일"],
  [0, "전체"],
  // -1 은 날짜 두 개를 직접 고르는 자리다 (2026-12-30 사용자 요청)
  [-1, "직접"],
];
const SHOP = { pc: "PC 하드웨어", interior: "인테리어" } as const;

interface LogRow {
  seq: number;
  type: string;
  actor: string;
  message: string;
  occurred_at: string;
  ref_kind: string | null;
  ref_id: number | null;
}

function LogTab({ tick, onError, onAsk }: Pick<PageProps, "tick" | "onError"> & { onAsk: AskFn }) {
  const [days, setDays] = useState(30);
  const [kind, setKind] = useState("");
  // 기간을 직접 고를 때 쓰는 두 날짜 (2026-12-30 사용자 요청). 둘 다 비면 days 로 본다.
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const custom = days === -1;
  // 날짜 묶음은 다 닫은 채로 연다 (2026-12-30 사용자 지시). 이 값이 올라가면 다 펼친다.
  const [spread, setSpread] = useState(0);
  const { data } = useData(
    () =>
      api.get<{ rows: LogRow[]; days: { day: string; count: number }[]; storefront: string }>(
        custom
          ? `/api/admin/events/log?since=${since}&until=${until}`
          : `/api/admin/events/log?days=${days}`,
      ),
    [tick, days, since, until],
    onError,
  );
  if (!data) return <p className="empty">불러오는 중…</p>;
  const rows = data.rows.filter((r) => !kind || r.type === kind);
  // 종류 고르개는 지금 기간에 실제로 있는 것만 보여 준다
  const kinds = [...new Set(data.rows.map((r) => r.type))].sort(
    (a, b) =>
      data.rows.filter((r) => r.type === b).length - data.rows.filter((r) => r.type === a).length,
  );
  const byDay = new Map<string, LogRow[]>();
  for (const row of rows) {
    const day = kstDay(row.occurred_at);
    byDay.set(day, [...(byDay.get(day) ?? []), row]);
  }
  const label = (type: string) => LOG_LABEL[type] ?? [type, "gray" as Tone];

  return (
    <>
      <div className="lgbar">
        <Seg
          label="기간"
          value={String(days)}
          onPick={(v) => setDays(Number(v))}
          options={DAYS.map(([d, text]) => [String(d), text] as [string, string])}
        />
        {custom && (
          <span className="lgwhen">
            <input
              type="date"
              value={since}
              max={until || undefined}
              aria-label="시작 날짜"
              onChange={(e) => setSince(e.target.value)}
            />
            <em>~</em>
            <input
              type="date"
              value={until}
              min={since || undefined}
              aria-label="끝 날짜"
              onChange={(e) => setUntil(e.target.value)}
            />
          </span>
        )}
        <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="작업 종류">
          <option value="">모든 종류 {data.rows.length}건</option>
          {kinds.map((k) => (
            <option key={k} value={k}>
              {label(k)[0]} {data.rows.filter((r) => r.type === k).length}건
            </option>
          ))}
        </select>
        <button type="button" className="pick" onClick={() => setSpread((n) => n + 1)}>
          다 펼치기
        </button>
        <span className="lgshop">
          {SHOP[data.storefront as keyof typeof SHOP] ?? data.storefront} 기록
        </span>
      </div>
      <p className="stnote">
        <Say>
          이 어드민에서 일어난 일을 시각 순으로 쌓아 둔 기록입니다. PC 하드웨어와 인테리어는 자료가
          따로 있어 서로 섞이지 않습니다.
        </Say>
      </p>
      {!rows.length ? (
        <p className="empty">이 기간에 쌓인 기록이 없습니다.</p>
      ) : (
        [...byDay.entries()].map(([day, list]) => (
          <details className="box lgday" key={`${day}:${spread}`} open={spread > 0}>
            <summary>
              {day} <small>{list.length}건</small>
              {/* 이 날짜 치를 센터장에게 넘긴다. 줄이 많을 수 있어 요약만 보낸다 */}
              <More
                ask={onAsk}
                label={`${day} 작업 로그`}
                question={`${day} 작업 로그 ${list.length}건입니다. 그날 무슨 일이 있었는지 정리해 주세요.
종류별 건수: ${[...new Set(list.map((r) => r.type))]
                  .map((t) => `${label(t)[0]} ${list.filter((r) => r.type === t).length}건`)
                  .join(", ")}
${list
  .slice(0, 20)
  .map((r) => `- ${r.occurred_at.slice(11, 16)} ${r.actor}: ${r.message.slice(0, 120)}`)
  .join("\n")}`}
              />
            </summary>
            <ol className="lglist">
              {list.map((row) => (
                <li key={row.seq}>
                  <Chip tone={label(row.type)[1]}>{label(row.type)[0]}</Chip>
                  {row.message.length > 90 ? (
                    <details>
                      <summary>{row.message.slice(0, 88)}…</summary>
                      <p>{row.message}</p>
                    </details>
                  ) : (
                    <p>{row.message}</p>
                  )}
                  <small>
                    {row.actor} · {when(row.occurred_at)}
                  </small>
                </li>
              ))}
            </ol>
          </details>
        ))
      )}
    </>
  );
}

export function RunsPage(props: PageProps) {
  // 고객 정보에서 '처리 상태 보기'로 들어오면 /admin/runs?quote=번호 — 그때는 절차 탭으로 연다
  const [tab, setTab] = useState<"log" | "runs">(() =>
    new URLSearchParams(window.location.search).get("quote") ? "runs" : "log",
  );
  // 날짜 줄의 '›' 로 넘어온 물음. 바닥 띠가 받아 센터장에게 보낸다 (2026-12-30).
  const [topic, setTopic] = useState<Topic | null>(null);
  return (
    <div className="v17 v2">
      <div className="cshead">
        <h1>작업 로그</h1>
        <Seg<"log" | "runs">
          label="보기"
          value={tab}
          onPick={setTab}
          options={[
            ["log", "작업 로그"],
            ["runs", "절차 기록"],
          ]}
        />
      </div>
      {tab === "log" ? (
        <LogTab tick={props.tick} onError={props.onError} onAsk={setTopic} />
      ) : (
        <RunsTab {...props} />
      )}
      {/* 에이전트는 모든 화면과 같은 자리 — 바닥 띠다 (2026-12-30 사용자 지시) */}
      <CenterBar
        area="runs"
        intro="어드민에 쌓인 작업 기록을 함께 봅니다. 날짜 줄의 › 를 누르면 그날 치를 정리해 줍니다."
        tick={props.tick}
        toast={props.toast}
        onError={props.onError}
        topic={topic}
        onClearTopic={() => setTopic(null)}
      />
    </div>
  );
}

function RunsTab({ tick, onError }: PageProps) {
  const [query, setQuery] = useState(() => {
    const quote = new URLSearchParams(window.location.search).get("quote");
    return quote ? `견적 ${quote}` : "";
  });
  const [day, setDay] = useState<"today" | "all">("all");
  const [status, setStatus] = useState("ALL");
  const [selected, setSelected] = useState<number | null>(null);
  const { data } = useData(() => api.get<WorkRun[]>("/api/admin/work/runs"), [tick], onError);
  const today = kstDay(now());
  const scope = (data ?? []).filter(
    (r) => (day === "all" || kstDay(r.created_at) === today) && matchRun(r, query),
  );
  const rows = scope.filter((r) => status === "ALL" || r.status === status);
  const current = rows.some((r) => r.run_id === selected) ? selected : (rows[0]?.run_id ?? null);

  return (
    <>
      <div className="cshead cshead-sub">
        <Seg
          label="실행 상태"
          value={status}
          onPick={setStatus}
          options={[
            ["ALL", `전체 ${scope.length}`],
            ...Object.entries(RUN_STATUS)
              .filter(([k]) => k !== "RUNNING")
              .map(
                ([k, [text]]) =>
                  [k, `${text} ${scope.filter((r) => r.status === k).length}`] as [string, string],
              ),
          ]}
        />
        <select
          value={day}
          onChange={(e) => setDay(e.target.value as "today" | "all")}
          aria-label="날짜"
        >
          <option value="all">전체 기간</option>
          <option value="today">오늘</option>
        </select>
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="실행·견적 번호 검색"
          aria-label="실행·견적 번호 검색"
        />
      </div>
      <p className="stnote">
        <Say>
          <b>결제 견적 처리 같은 업무 실행만 남습니다. 보기 전용입니다.</b> 지금은 결제만으로 실행이
          시작되지 않고 실행 API를 불러야 생깁니다. 목록은 최근 50건입니다.
        </Say>
      </p>
      <div className="rngrid">
        <section className="box slbox">
          <div className="slhead">
            <h2>실행 목록</h2>
            <small>{rows.length}건</small>
          </div>
          <ul className="rnlist">
            {rows.map((r) => {
              const quote = quoteNo(r.source_ref);
              return (
                <li key={r.run_id}>
                  <button
                    type="button"
                    aria-current={r.run_id === current}
                    onClick={() => setSelected(r.run_id)}
                  >
                    <span>
                      <b>실행 #{r.run_id}</b>
                      {statusChip(RUN_STATUS, r.status)}
                    </span>
                    <small>
                      {runTitle(r.procedure)} · {quote ? `견적 ${quote}번` : r.source_ref}
                    </small>
                    <small>{when(r.created_at)}</small>
                  </button>
                </li>
              );
            })}
            {!rows.length && (
              <li className="slsub">{data ? "조건에 맞는 실행이 없습니다." : "불러오는 중…"}</li>
            )}
          </ul>
        </section>
        <section className="box slbox">
          {current !== null ? (
            <RunView key={current} id={current} tick={tick} onError={onError} />
          ) : (
            <p className="slsub">왼쪽에서 실행을 고르세요.</p>
          )}
        </section>
      </div>
    </>
  );
}
