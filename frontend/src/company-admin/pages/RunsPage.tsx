// 실행 기록(시안 v17): 실행 목록 · 요약(멈춘 이유)과 단계·담당 요청·조회 근거·만든 서류. 보기 전용.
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

export function RunsPage({ tick, onError }: PageProps) {
  // 고객 정보에서 '처리 상태 보기'로 들어오면 /admin/runs?quote=번호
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
    <div className="v17 v2">
      <div className="cshead">
        <h1>실행 기록</h1>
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
    </div>
  );
}
