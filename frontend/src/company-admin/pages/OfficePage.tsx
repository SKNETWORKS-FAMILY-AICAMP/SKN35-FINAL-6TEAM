// 2D 오피스: 부서별 방에 AI 에이전트·직원·서류(이슈 카드)가 놓이고, 실시간 이벤트가 오면 해당 방이 깜빡인다.
import { useEffect, useRef, useState } from "react";
import type { PageProps } from "../AdminApp";
import { api } from "../api";
import { DEPT_SHORT, when } from "../format";
import type { DeptCode, OfficeState } from "../types";
import { Badge, Panel, PriorityBadge, TypeBadge } from "../ui";
import { useData } from "../useData";
import { ActivityList } from "./HomePage";

const LAYOUT: DeptCode[][] = [
  ["INTAKE", "HANDOFF", "SUPPORT"],
  ["TECH", "AS", "CLAIM", "SALES"],
];

export function OfficePage({ tick, onError }: PageProps) {
  const { data } = useData(() => api.get<OfficeState>("/api/admin/office"), [tick], onError);
  const [flash, setFlash] = useState<DeptCode | null>(null);
  const lastSeq = useRef(0);

  useEffect(() => {
    if (!data) return;
    const latest = data.events[data.events.length - 1];
    if (lastSeq.current && latest && latest.seq > lastSeq.current && latest.department) {
      setFlash(latest.department);
      const timer = window.setTimeout(() => setFlash(null), 1600);
      lastSeq.current = data.last_seq;
      return () => window.clearTimeout(timer);
    }
    lastSeq.current = data.last_seq;
  }, [data]);

  if (!data) return <p className="adm-muted">불러오는 중…</p>;
  const room = (code: DeptCode) => data.rooms.find((r) => r.code === code);
  const latestBy = (code: DeptCode) =>
    [...data.events].reverse().find((e) => e.department === code);

  return (
    <div className="adm-stack">
      <div className="adm-office-wrap">
        <div className="adm-office">
          {LAYOUT.map((row, ri) => (
            <div key={ri} className={`adm-office-row ${ri ? "is-teams" : "is-front"}`}>
              {row.map((code) => {
                const r = room(code);
                if (!r) return null;
                const papers = data.open_tickets.filter((t) => t.department_code === code);
                const latest = latestBy(code);
                const isFront = !r.parent_code || r.parent_code !== "SUPPORT";
                return (
                  <section
                    key={code}
                    className={`adm-room dept-${code.toLowerCase()} ${flash === code ? "is-flash" : ""}`}
                  >
                    <header>
                      <b>{r.name}</b>
                      {!isFront && <span className="adm-muted">{r.open + r.in_progress}건</span>}
                    </header>
                    <div className="adm-room-floor">
                      {r.agent_name && (
                        <div className="adm-avatar is-agent" title={r.agent_name}>
                          <span>🤖</span>
                          <small>{r.agent_name}</small>
                        </div>
                      )}
                      {r.members.slice(0, 4).map((m) => (
                        <div
                          key={m.user_id}
                          className={`adm-avatar ${m.role === "ADMIN" ? "is-admin" : ""}`}
                          title={m.display_name}
                        >
                          <span>{m.role === "ADMIN" ? "🧑‍💼" : "🧑‍💻"}</span>
                          <small>{m.display_name.split(" ")[0]}</small>
                        </div>
                      ))}
                    </div>
                    <div className="adm-room-desk">
                      {code === "INTAKE" &&
                        (data.live_consultations.length ? (
                          data.live_consultations.slice(0, 4).map((c) => (
                            <div
                              key={c.consultation_id}
                              className="adm-paper is-live"
                              title={c.purpose}
                            >
                              <span>💬 {c.customer}</span>
                              <small>{c.purpose}</small>
                            </div>
                          ))
                        ) : (
                          <small className="adm-muted">진행 중 상담 없음</small>
                        ))}
                      {(code === "HANDOFF" || code === "SUPPORT") && (
                        <small className="adm-muted">
                          {latest ? `최근: ${latest.message}` : "대기 중"}
                        </small>
                      )}
                      {!isFront &&
                        (papers.length ? (
                          papers.slice(0, 5).map((t) => (
                            <div
                              key={t.ticket_id}
                              className={`adm-paper prio-${t.priority.toLowerCase()}`}
                              title={t.title}
                            >
                              <span>
                                <TypeBadge type={t.type} />{" "}
                                {t.priority === "URGENT" || t.priority === "HIGH" ? (
                                  <PriorityBadge priority={t.priority} />
                                ) : null}
                              </span>
                              <small>
                                #{t.ticket_id} {t.title}
                              </small>
                            </div>
                          ))
                        ) : (
                          <small className="adm-muted">처리할 서류 없음</small>
                        ))}
                      {!isFront && papers.length > 5 && (
                        <small className="adm-muted">외 {papers.length - 5}건</small>
                      )}
                    </div>
                  </section>
                );
              })}
            </div>
          ))}
        </div>
        <Panel title="실시간 활동" className="adm-office-log">
          <div className="adm-scroll">
            <ActivityList events={data.events.slice(-20)} />
          </div>
          <p className="adm-muted adm-note">
            마지막 순번 #{data.last_seq}
            {data.events.length > 0 &&
              ` · ${when(data.events[data.events.length - 1].occurred_at)}`}
          </p>
        </Panel>
      </div>
      <p className="adm-muted adm-note">
        방 색 테두리가 깜빡이면 그 부서에 새 일이 생긴 것입니다. 서류는 아직 끝나지 않은 이슈이며{" "}
        {Object.keys(DEPT_SHORT).length}개 부서 중 팀 방 4곳에 놓입니다.
        <Badge tone="muted">긴급·높음만 우선순위 배지 표시</Badge>
      </p>
    </div>
  );
}
