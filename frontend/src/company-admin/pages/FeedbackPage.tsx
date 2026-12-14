// 고객 피드백(시안 v17, 관리자): 상담 기록(목적·원한 분야·결제 여부)과 이슈(유형·요청)에서 셀 수 있는 것만 보여 준다.
// 별점·만족도 같은 직접 평가는 저장된 곳이 없어 '아직 알 수 없는 것' 표로 따로 적는다. 새 표·API를 만들지 않고 기존 판매 통계·이슈 API를 읽는다.
import { useState } from "react";
import type { PageProps } from "../AdminApp";
import { api } from "../api";
import { BarCell, Chip, Seg, type ChipTone } from "../components/v2";
import { CATEGORY_LABEL, STATUS_LABEL, TYPE_LABEL, when } from "../format";
import type { SalesStats, Ticket, TicketStatus, TicketType } from "../types";
import { useData } from "../useData";

type Period = SalesStats["period"];
const TYPE_TONE: Record<TicketType, ChipTone> = {
  INQUIRY: "gray",
  ERROR: "red",
  ISSUE: "blue",
  CLAIM: "amber",
  SALES: "green",
};
const STATUS_TONE: Record<TicketStatus, ChipTone> = {
  NEW: "red",
  CLASSIFIED: "amber",
  IN_PROGRESS: "blue",
  DONE: "gray",
};
const maxOf = (values: number[]) => Math.max(1, ...values);

function Counts({
  head,
  rows,
  unit,
}: {
  head: [string, string];
  rows: [string, number][];
  unit: string;
}) {
  if (!rows.length) return <p className="slsub">기록이 없습니다.</p>;
  const max = maxOf(rows.map((r) => r[1]));
  return (
    <table className="sltable">
      <thead>
        <tr>
          <th>{head[0]}</th>
          <th>{head[1]}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([name, value]) => (
          <tr key={name}>
            <td>{name}</td>
            <BarCell value={value} max={max} text={`${value.toLocaleString()}${unit}`} />
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function FeedbackPage({ tick, go, onError }: PageProps) {
  const [period, setPeriod] = useState<Period>("day");
  const [type, setType] = useState<"ALL" | TicketType>("ALL");
  const stats = useData(
    () => api.get<SalesStats>(`/api/admin/stats/sales?period=${period}`),
    [tick, period],
    onError,
  ).data;
  const tickets =
    useData(() => api.get<Ticket[]>("/api/admin/tickets"), [tick], onError).data ?? [];

  const consultations = stats?.summary.consultations ?? 0;
  const converted = Math.min(
    consultations,
    Math.round((stats?.summary.conversion ?? 0) * consultations),
  );
  const lost = consultations - converted;
  const open = tickets.filter((t) => t.status !== "DONE").length;
  const kinds = [...new Set(tickets.map((t) => t.type))];
  const shown = tickets.filter((t) => type === "ALL" || t.type === type);
  const demand = (stats?.demand_vs_sales ?? [])
    .map((d): [string, number] => [CATEGORY_LABEL[d.category] ?? d.category, d.demand])
    .sort((a, b) => b[1] - a[1]);

  return (
    <div className="v17 v2">
      <div id="view-fb" className="view">
        <div className="cshead">
          <h1>고객 피드백</h1>
          <Seg<Period>
            label="기간"
            value={period}
            onPick={setPeriod}
            options={[
              ["day", "최근 14일"],
              ["week", "최근 12주"],
              ["month", "최근 6개월"],
            ]}
          />
        </div>
        <p className="stnote">
          <b>별점이나 만족도처럼 고객이 직접 남기는 평가는 아직 없습니다.</b> 상담 기록과 이슈에서
          셀 수 있는 것만 보여 줍니다. 피드백 전용 API와 저장 표도 아직 없습니다.
        </p>
        {!stats ? (
          <p className="empty">불러오는 중…</p>
        ) : (
          <>
            <div className="slkpi fbkpi">
              <div className="box">
                <h3>상담</h3>
                <b>{consultations.toLocaleString()}건</b>
                <small>선택한 기간에 시작한 상담</small>
              </div>
              <div className="box">
                <h3>결제로 이어지지 않은 상담</h3>
                <b>
                  {lost.toLocaleString()}건
                  {consultations ? ` (${((lost / consultations) * 100).toFixed(1)}%)` : ""}
                </b>
                <small>24시간 안에 같은 고객의 결제 없음 · 이유는 알 수 없음</small>
              </div>
              <div className="box">
                <h3>이슈가 된 상담</h3>
                <b>{tickets.length}건</b>
                <small>전체 기간 · 아직 끝나지 않은 것 {open}건</small>
              </div>
            </div>
            <div className="fbmain">
              <section className="box slbox">
                <div className="slhead">
                  <h2>이슈가 된 고객 요청</h2>
                  <Seg<"ALL" | TicketType>
                    label="이슈 유형"
                    value={type}
                    onPick={setType}
                    options={[
                      ["ALL", `전체 ${tickets.length}`],
                      ...kinds.map(
                        (k) =>
                          [k, `${TYPE_LABEL[k]} ${tickets.filter((t) => t.type === k).length}`] as [
                            "ALL" | TicketType,
                            string,
                          ],
                      ),
                    ]}
                  />
                </div>
                <ul className="culist">
                  {shown.slice(0, 30).map((t) => (
                    <li key={t.ticket_id}>
                      <div>
                        <Chip tone={TYPE_TONE[t.type]}>{TYPE_LABEL[t.type]}</Chip> <b>{t.title}</b>{" "}
                        <Chip tone={STATUS_TONE[t.status]}>{STATUS_LABEL[t.status]}</Chip>
                      </div>
                      <small>
                        {t.customer ?? "고객 정보 없음"} · 접수 {when(t.created_at)}
                      </small>
                      <span className="fblinks">
                        <button
                          type="button"
                          className="lnk"
                          onClick={() => go("issues", `?ticket=${t.ticket_id}`)}
                        >
                          이슈 #{t.ticket_id} 보기
                        </button>
                        {t.user_id !== null && (
                          <button
                            type="button"
                            className="lnk"
                            onClick={() => go("customers", `?customer=${t.user_id}`)}
                          >
                            고객 정보
                          </button>
                        )}
                      </span>
                    </li>
                  ))}
                  {!shown.length && <li className="slsub">이슈가 된 상담이 없습니다.</li>}
                </ul>
                <p className="slsub">
                  요청 문장은 고객 말 그대로가 아니라 AI가 정리한 이슈 제목입니다.
                  {shown.length > 30 ? ` 최근 30건만 보여 줍니다(전체 ${shown.length}건).` : ""}
                </p>
              </section>
              <section className="box slbox">
                <div className="slhead">
                  <h2>이슈 유형</h2>
                </div>
                <Counts
                  head={["유형", "건수"]}
                  unit="건"
                  rows={kinds
                    .map((k): [string, number] => [
                      TYPE_LABEL[k],
                      tickets.filter((t) => t.type === k).length,
                    ])
                    .sort((a, b) => b[1] - a[1])}
                />
              </section>
            </div>
            <div className="sl2">
              <section className="box slbox">
                <div className="slhead">
                  <h2>어떤 목적으로 상담했나</h2>
                </div>
                <Counts
                  head={["목적", "상담 건수"]}
                  unit="건"
                  rows={stats.purposes.map((p): [string, number] => [p.purpose, p.count])}
                />
              </section>
              <section className="box slbox">
                <div className="slhead">
                  <h2>어떤 분야를 원했나</h2>
                </div>
                <Counts head={["분야", "원한 상담"]} unit="건" rows={demand} />
              </section>
            </div>
          </>
        )}
        <section className="box slbox">
          <div className="slhead">
            <h2>아직 알 수 없는 것</h2>
          </div>
          <table className="sltable fbgap">
            <thead>
              <tr>
                <th>알고 싶은 것</th>
                <th>지금 상태</th>
                <th>보려면 필요한 것</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>고객 만족도</td>
                <td>평가 기록 없음</td>
                <td>상담 뒤 평가를 받아 저장 (고객 화면 변경)</td>
              </tr>
              <tr>
                <td>불편했던 이유</td>
                <td>이유를 나누는 항목 없음</td>
                <td>이슈에 불편 이유 분류를 저장</td>
              </tr>
              <tr>
                <td>상담을 멈춘 단계</td>
                <td>단계 기록을 찾지 못함</td>
                <td>상담 단계가 바뀔 때마다 저장 (고객 화면·백엔드)</td>
              </tr>
              <tr>
                <td>'확인 불가' 경고를 보고도 고른 부품</td>
                <td>팀 시연 화면은 브라우저에서만 집계</td>
                <td>선택 이력을 DB에 저장</td>
              </tr>
            </tbody>
          </table>
        </section>
        <p className="foot">
          목적·분야·상담 수는 판매 통계 화면과 같은 값입니다 · 이슈 목록은 상담·이슈 화면과 같은
          값입니다 · 관리자만 볼 수 있습니다
        </p>
      </div>
    </div>
  );
}
