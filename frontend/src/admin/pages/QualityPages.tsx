import type { AdminDomain } from "../../features/pc-consult/seller/adminSession";
import { useAdminResource } from "../api/useAdminResource";
import { Panel, ResourceView, StatusText } from "../components/AdminParts";
import { UnavailableNote } from "../components/Kit";
import type { QualityRun, VoiceSummary } from "../contracts";
import { formatCount, formatDateTime } from "../format";

function metricText(value: number, unit: string) {
  if (unit === "ms") return `${(value / 1000).toFixed(value < 10_000 ? 1 : 0)}초`;
  if (unit === "%") return `${value.toFixed(1)}%`;
  return `${formatCount(value)}${unit}`;
}

function passes(metric: QualityRun["metrics"][number]) {
  if (metric.target === null) return null;
  return metric.better === "higher" ? metric.value >= metric.target : metric.value <= metric.target;
}

/* ── 성능·품질 ─────────────────────────────────────────────────────── */

export function QualityPage({
  domain,
  onAccessLost,
}: {
  domain: AdminDomain;
  onAccessLost: (status: number) => void;
}) {
  const runs = useAdminResource<QualityRun[]>(domain, "/quality/runs", { onAccessLost });
  return (
    <div className="adm-page adm-page-wide">
      <header className="adm-page-head">
        <h2>성능·품질</h2>
        <p>
          평가 데이터로 잰 결과와 운영 기록에서 잰 결과를 나눠 봅니다. 모든 결과에 표본 수, 실패 수,
          코드 판, 모델, 환경이 붙어 있습니다.
        </p>
      </header>
      <ResourceView
        state={runs.state}
        onRetry={runs.reload}
        unavailable={
          <UnavailableNote
            what="저장된 평가 결과가 아직 없습니다."
            hash={`#admin-${domain}/quality`}
          />
        }
      >
        {(rows) =>
          rows.length === 0 ? (
            <p className="adm-state">평가 결과가 없습니다.</p>
          ) : (
            <div className="adm-quality">
              {rows.map((run) => (
                <Panel
                  key={run.run_id}
                  title={run.suite}
                  meta={
                    <span className="adm-tag">
                      {run.source === "benchmark" ? "평가 데이터" : "운영 기록"}
                    </span>
                  }
                >
                  <p className="adm-small">
                    {formatDateTime(run.ran_at)} · 코드 {run.code_version} · {run.model} ·{" "}
                    {run.environment} · 표본 {formatCount(run.samples)} · 실패{" "}
                    {formatCount(run.failed)}
                  </p>
                  <div
                    className="adm-table-wrap"
                    tabIndex={0}
                    role="region"
                    aria-label={`${run.suite} 결과`}
                  >
                    <table className="adm-table adm-table-compact" aria-label={`${run.suite} 지표`}>
                      <thead>
                        <tr>
                          <th scope="col">지표</th>
                          <th scope="col" className="adm-num">
                            값
                          </th>
                          <th scope="col" className="adm-num">
                            목표
                          </th>
                          <th scope="col">판정</th>
                        </tr>
                      </thead>
                      <tbody>
                        {run.metrics.map((metric) => {
                          const ok = passes(metric);
                          return (
                            <tr key={metric.name}>
                              <th scope="row">{metric.name}</th>
                              <td className="adm-num">{metricText(metric.value, metric.unit)}</td>
                              <td className="adm-num">
                                {metric.target === null
                                  ? "–"
                                  : `${metric.better === "higher" ? "≥" : "≤"} ${metricText(metric.target, metric.unit)}`}
                              </td>
                              <td>
                                {ok === null ? (
                                  "–"
                                ) : (
                                  <StatusText tone={ok ? "ok" : "attn"}>
                                    {ok ? "목표 안" : "목표 밖"}
                                  </StatusText>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </Panel>
              ))}
            </div>
          )
        }
      </ResourceView>
    </div>
  );
}

/* ── 음성 상담 ─────────────────────────────────────────────────────── */

export function VoicePage({
  domain,
  onAccessLost,
}: {
  domain: AdminDomain;
  onAccessLost: (status: number) => void;
}) {
  const voice = useAdminResource<VoiceSummary>(domain, "/voice/summary", { onAccessLost });
  return (
    <div className="adm-page">
      <header className="adm-page-head">
        <h2>음성 상담</h2>
        <p>
          음성으로 들어온 상담의 받아쓰기, 상품명 확인, 단계별 응답 시간입니다. 녹음과 대화 원문은
          이 화면에 보이지 않습니다.
        </p>
      </header>
      <ResourceView
        state={voice.state}
        onRetry={voice.reload}
        unavailable={
          <UnavailableNote
            what="음성 상담 기록을 서버에 모으는 기능이 아직 연결되지 않았습니다. 지금은 상담 화면의 턴 시간 기록으로만 잽니다."
            hash={`#admin-${domain}/voice`}
          />
        }
      >
        {(data) => (
          <>
            <dl className="adm-facts" aria-label="음성 상담 요약">
              <div>
                <dt>음성 상담</dt>
                <dd className="adm-num">{formatCount(data.voice_sessions)}건</dd>
              </div>
              <div>
                <dt>글 입력으로 바꿈</dt>
                <dd className="adm-num">{formatCount(data.switched_to_text)}건</dd>
              </div>
              <div>
                <dt>받아쓰기 오류</dt>
                <dd className="adm-num">{formatCount(data.stt_errors)}건</dd>
              </div>
              <div>
                <dt>상품명 다시 물음</dt>
                <dd className="adm-num">
                  {formatCount(data.name_checks.asked)}건 · 고침{" "}
                  {formatCount(data.name_checks.corrected)}
                </dd>
              </div>
            </dl>
            <Panel title="단계별 응답 시간" meta={`${formatDateTime(data.since)}부터`}>
              <table className="adm-table adm-stages" aria-label="단계별 응답 시간">
                <thead>
                  <tr>
                    <th scope="col">단계</th>
                    <th scope="col" className="adm-num">
                      p50
                    </th>
                    <th scope="col" className="adm-num">
                      p95
                    </th>
                    <th scope="col" className="adm-num">
                      표본
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {data.latency_ms.map((row) => (
                    <tr key={row.stage}>
                      <th scope="row">{row.stage}</th>
                      <td className="adm-num">
                        {row.p50 === null ? "미측정" : metricText(row.p50, "ms")}
                      </td>
                      <td className="adm-num">
                        {row.p95 === null ? "미측정" : metricText(row.p95, "ms")}
                      </td>
                      <td className="adm-num">{formatCount(row.samples)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Panel>
            <Panel title="파이프라인">
              <dl className="adm-mini">
                <div>
                  <dt>받아쓰기</dt>
                  <dd>{data.pipeline.stt}</dd>
                </div>
                <div>
                  <dt>상담 답</dt>
                  <dd>{data.pipeline.llm}</dd>
                </div>
                <div>
                  <dt>읽기</dt>
                  <dd>{data.pipeline.tts}</dd>
                </div>
                <div>
                  <dt>판</dt>
                  <dd>{data.pipeline.version}</dd>
                </div>
              </dl>
            </Panel>
          </>
        )}
      </ResourceView>
    </div>
  );
}
