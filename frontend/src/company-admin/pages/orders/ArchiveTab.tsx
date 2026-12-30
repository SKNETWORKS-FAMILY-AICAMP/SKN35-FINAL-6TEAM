// 서류함: 받은 서류와 만든 서류를 한자리에서 찾는다 (2026-12-30 사용자 지시).
// 고객 조회와 같은 모양 — 날짜·서류 종류·부품·회사명으로 찾고, 처리 이력을 본다.
import { useState } from "react";
import { api } from "../../api";
import { Chip } from "../../components/v2";
import { PART, when } from "../../format";
import { Say } from "../../ui";
import { useData } from "../../useData";

type PaperRow = {
  file_id?: number;
  purchase_id?: number;
  inbound_id?: number;
  kind: string;
  label: string;
  side: string;
  filename: string;
  transaction_id: string;
  supplier: string;
  status: string;
  result: string;
  memo: string;
  created_at: string;
};

type Found = {
  rows: PaperRow[];
  kinds: { key: string; label: string }[];
  counts: { received: number; made: number };
};

const STATUS_LABEL: Record<string, [string, "gray" | "amber" | "green" | "red"]> = {
  DRAFT: ["검수 전", "gray"],
  REVIEWED: ["검수함", "amber"],
  CONFIRMED: ["등록", "green"],
  LINKED: ["재고 연동", "green"],
  REJECTED: ["반려", "red"],
  DONE: ["확정", "green"],
  CANCELLED: ["접음", "red"],
};

export function ArchiveTab({
  tick,
  onError,
  onAsk,
}: {
  tick: number;
  onError: (e: unknown) => void;
  onAsk: (t: { label: string; question: string }) => void;
}) {
  const [q, setQ] = useState("");
  const [sent, setSent] = useState("");
  const [kind, setKind] = useState("");
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const { data } = useData(
    () =>
      api.get<Found>(
        `/api/admin/work/papers?q=${encodeURIComponent(sent)}&kind=${kind}&since=${since}&until=${until}`,
      ),
    [tick, sent, kind, since, until],
    onError,
  );
  const rows = data?.rows ?? [];
  const kinds = data?.kinds ?? [];

  return (
    <div id="view-archive" className="view">
      <div className="cshead">
        <h2 className="cshead-sub">서류함</h2>
      </div>
      <p className="stnote">
        <Say>
          받은 서류(거래명세서·입고증·영수증)와 만든 서류(발주서·지출결의서)를 한자리에서 찾습니다.{" "}
          <b>회사명 · 서류 번호 · {PART} 이름 · 품목 키</b> 어디에나 걸립니다.
        </Say>
      </p>

      <form
        className="box arfind"
        onSubmit={(e) => {
          e.preventDefault();
          setSent(q.trim());
        }}
      >
        <label>
          <span>찾을 말</span>
          <input
            type="search"
            value={q}
            placeholder="예: 이음 인테리어 · BILLY · BW-DEMO-PC-2612-01"
            onChange={(e) => setQ(e.target.value)}
          />
        </label>
        <label>
          <span>서류 종류</span>
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="">모두</option>
            {kinds.map((k) => (
              <option key={k.key} value={k.key}>
                {k.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>부터</span>
          <input type="date" value={since} onChange={(e) => setSince(e.target.value)} />
        </label>
        <label>
          <span>까지</span>
          <input type="date" value={until} onChange={(e) => setUntil(e.target.value)} />
        </label>
        <div className="arfindact">
          <button type="submit" className="act go">
            찾기
          </button>
          <button
            type="button"
            className="act"
            onClick={() => {
              setQ("");
              setSent("");
              setKind("");
              setSince("");
              setUntil("");
            }}
          >
            지우기
          </button>
        </div>
      </form>

      <p className="arcount">
        받은 서류 {data?.counts.received ?? 0}장 · 만든 서류 {data?.counts.made ?? 0}장
        {sent && ` · ‘${sent}’ 로 찾음`}
      </p>

      <table className="intable arlist">
        <caption>서류 {rows.length}장</caption>
        <thead>
          <tr>
            <th scope="col">서류</th>
            <th scope="col">갈래</th>
            <th scope="col">거래·문서 번호</th>
            <th scope="col">회사</th>
            <th scope="col">상태</th>
            <th scope="col">날짜</th>
            <th scope="col" />
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && (
            <tr>
              <td colSpan={7} className="empty">
                찾은 서류가 없습니다.
              </td>
            </tr>
          )}
          {rows.map((row) => {
            const [label, tone] = STATUS_LABEL[row.status] ?? [row.status, "gray" as const];
            return (
              <tr key={`${row.side}${row.file_id ?? row.purchase_id}`}>
                <th scope="row">
                  <b>{row.label}</b>
                  <small>{row.filename}</small>
                </th>
                <td>
                  <Chip tone={row.side === "만든 서류" ? "green" : "gray"}>{row.side}</Chip>
                </td>
                <td>{row.transaction_id}</td>
                <td>{row.supplier || "–"}</td>
                <td>
                  <Chip tone={tone}>{label}</Chip>
                  {row.result !== "ok" && <Chip tone="amber">덜 읽힘</Chip>}
                </td>
                <td className="inwhere">{when(row.created_at)}</td>
                <td>
                  <button
                    type="button"
                    className="act tiny"
                    onClick={() =>
                      onAsk({
                        label: `${row.label} ${row.transaction_id}`,
                        question: `${row.transaction_id} ${row.label}에 대해 알려 주세요. 회사는 ${row.supplier || "모름"}, 상태는 ${label}입니다.`,
                      })
                    }
                  >
                    ›
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
