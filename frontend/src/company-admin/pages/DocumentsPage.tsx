// 정책 관리(관리자): 기업 문서를 올리고 고쳐 상담·이슈 처리의 근거로 쓴다.
// 2026-12-30 사용자 지시로 '상품' 탭(빈 화면, 상품 관리와 겹침)과 '판매 정책' 탭
// (저장만 되고 고객 견적은 data/fixtures/companies.json 을 읽어 연결되지 않음)을 없앴다.
import { CenterBar } from "../components/AgentBar";
import { useState, type FormEvent } from "react";
import type { PageProps } from "../AdminApp";
import { api } from "../api";
import { Chip } from "../components/v2";
import { when } from "../format";
import type { DocumentDetail, DocumentRow, Evidence } from "../types";
import { useData } from "../useData";

const KIND_LABEL = { POLICY: "정책", MANUAL: "매뉴얼", FAQ: "FAQ" } as const;
const NOTE =
  "올린 문서는 센터장 조언과 이슈 처리 제안의 근거를 찾을 때 쓰입니다. 문서를 지우는 API는 없습니다.";
type Common = Pick<PageProps, "onError" | "toast">;

type EditState = {
  doc: DocumentDetail | null;
  title: string;
  kind: DocumentRow["kind"];
  content: string;
};

function DocsTab({
  docs,
  reload,
  onError,
  toast,
}: Common & { docs: DocumentRow[] | null; reload: () => void }) {
  const [selected, setSelected] = useState<number | null>(null);
  const [edit, setEdit] = useState<EditState | null>(null);
  const [saving, setSaving] = useState(false);
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<Evidence[] | null>(null);
  const current = selected ?? docs?.[0]?.doc_id ?? null;
  const [version, setVersion] = useState(0);
  const { data: doc } = useData(
    () =>
      current === null
        ? Promise.resolve(null)
        : api.get<DocumentDetail>(`/api/admin/documents/${current}`),
    [current, version],
    onError,
  );
  const shown = doc && doc.doc_id === current ? doc : null;
  const valid = edit !== null && edit.title.trim().length > 0 && edit.content.trim().length >= 20;

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!edit || !valid) return;
    setSaving(true);
    try {
      const body = { title: edit.title, kind: edit.kind, content: edit.content };
      const saved = edit.doc
        ? await api.put<DocumentDetail>(`/api/admin/documents/${edit.doc.doc_id}`, body)
        : await api.post<DocumentDetail>("/api/admin/documents", body);
      toast(`반영 완료: ${saved.title} (${saved.chunk_count}문단)`);
      setEdit(null);
      setSelected(saved.doc_id);
      setVersion((v) => v + 1);
      reload();
    } catch (e) {
      onError(e);
    } finally {
      setSaving(false);
    }
  }
  async function search(event: FormEvent) {
    event.preventDefault();
    if (query.trim().length < 2) return;
    try {
      setHits(await api.post<Evidence[]>("/api/admin/documents/search", { query }));
    } catch (e) {
      onError(e);
    }
  }

  return (
    <div className="pddocs">
      <div className="pdleft">
        <section className="box">
          <div className="slhead">
            <h2>기업 문서</h2>
            <button
              type="button"
              className="act"
              onClick={() => setEdit({ doc: null, title: "", kind: "POLICY", content: "" })}
            >
              새 문서
            </button>
          </div>
          <div>
            {(docs ?? []).map((d) => (
              <button
                key={d.doc_id}
                type="button"
                className="csrow"
                aria-current={!edit && d.doc_id === current}
                onClick={() => {
                  setEdit(null);
                  setSelected(d.doc_id);
                }}
              >
                <span className="l1">
                  <Chip tone="gray">{KIND_LABEL[d.kind]}</Chip>
                  <small>v{d.version}</small>
                </span>
                <b>{d.title}</b>
                <span className="l2">
                  <small>
                    {d.status === "INDEXED"
                      ? `검색 문단 ${d.chunk_count}개`
                      : d.status === "FAILED"
                        ? "반영 실패"
                        : "반영 중"}{" "}
                    · {when(d.updated_at)}
                  </small>
                </span>
              </button>
            ))}
            {docs && !docs.length && <p className="empty">올린 문서가 없습니다.</p>}
          </div>
        </section>
        <section className="box">
          <div className="slhead">
            <h2>문서 찾아보기</h2>
          </div>
          <form className="pdsearch" onSubmit={search}>
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="예: 반품 배송비"
              aria-label="문서에서 찾을 말"
            />
            <button type="submit" className="act" disabled={query.trim().length < 2}>
              찾기
            </button>
          </form>
          {hits &&
            (hits.length ? (
              <ul className="hist">
                {hits.map((h) => (
                  <li key={h.chunk_key}>
                    <small>
                      {h.title} · {h.publisher} · {h.scope === "public" ? "공개 근거" : "우리 문서"}{" "}
                      · 점수 {h.score}
                    </small>
                    “{h.quote}”{" "}
                    {h.url && (
                      <a className="lnk" href={h.url} target="_blank" rel="noreferrer">
                        원문
                      </a>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="slsub">찾은 문단이 없습니다.</p>
            ))}
        </section>
      </div>
      <section className="box">
        {edit ? (
          <form onSubmit={save} noValidate>
            <div className="slhead">
              <h2>
                {edit.doc
                  ? `문서 고치기 (v${edit.doc.version} → v${edit.doc.version + 1})`
                  : "새 문서"}
              </h2>
            </div>
            <div className="pddocform">
              <label>
                제목
                <input
                  value={edit.title}
                  maxLength={200}
                  onChange={(e) => setEdit({ ...edit, title: e.target.value })}
                />
              </label>
              <label>
                종류
                <select
                  value={edit.kind}
                  onChange={(e) =>
                    setEdit({ ...edit, kind: e.target.value as DocumentRow["kind"] })
                  }
                >
                  {Object.entries(KIND_LABEL).map(([key, label]) => (
                    <option key={key} value={key}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="wide">
                본문 <small>제목(#)과 빈 줄로 문단을 나눕니다 (20자 이상)</small>
                <textarea
                  rows={14}
                  value={edit.content}
                  onChange={(e) => setEdit({ ...edit, content: e.target.value })}
                />
              </label>
            </div>
            <div className="pdacts">
              <button type="submit" className="act go" disabled={saving || !valid}>
                {saving ? "반영 중…" : "저장하고 반영"}
              </button>{" "}
              <button type="button" className="act" onClick={() => setEdit(null)}>
                취소
              </button>
            </div>
          </form>
        ) : shown ? (
          <>
            <div className="cstitle">
              <div>
                <h2>{shown.title}</h2>
                <p>
                  {KIND_LABEL[shown.kind]} · v{shown.version} · 검색 문단 {shown.chunks.length}개
                  {shown.uploaded_by_name ? ` · ${shown.uploaded_by_name}` : ""}
                </p>
              </div>
              <button
                type="button"
                className="act"
                onClick={() =>
                  setEdit({
                    doc: shown,
                    title: shown.title,
                    kind: shown.kind,
                    content: shown.content,
                  })
                }
              >
                고치기
              </button>
            </div>
            <ol className="pdchunks">
              {shown.chunks.map((chunk, i) => (
                <li key={i}>
                  <pre>{chunk}</pre>
                </li>
              ))}
            </ol>
          </>
        ) : (
          <p className="empty">{current === null ? "새 문서를 올려 주세요." : "불러오는 중…"}</p>
        )}
      </section>
    </div>
  );
}

export function DocumentsPage({ tick, toast, onError }: PageProps) {
  const { data, reload } = useData(
    () => api.get<DocumentRow[]>("/api/admin/documents"),
    [tick],
    onError,
  );
  return (
    <div className="v17 v2">
      <div className="cshead">
        <h1>정책 관리</h1>
        <p className="csnum">
          기업 문서 <b>{data?.length ?? 0}건</b>
        </p>
      </div>
      <p className="stnote">{NOTE}</p>
      <DocsTab docs={data} reload={reload} onError={onError} toast={toast} />
      {/* 에이전트는 모든 화면과 같은 자리 — 바닥 띠다 (2026-12-30 사용자 지시) */}
      <CenterBar
        area="documents"
        intro="올라온 기업 문서를 함께 봅니다. 빠진 정책이 있는지 물어보세요."
        tick={tick}
        toast={toast}
        onError={onError}
      />
    </div>
  );
}
