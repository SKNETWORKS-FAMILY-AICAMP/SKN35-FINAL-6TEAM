// 상품·정책(시안 v17, 관리자): 상품(API 없음) · 판매 정책 · 기업 문서
import { useState, type FormEvent } from "react";
import type { PageProps } from "../AdminApp";
import { adminStorefront, api } from "../api";
import { Chip, Seg } from "../components/v2";
import { STOREFRONT_CATEGORY_LABEL, when } from "../format";
import {
  checkPolicy,
  policyChanges,
  policyDraft,
  POLICY_FIELDS,
  type PolicyDraft,
} from "../policy";
import type { DocumentDetail, DocumentRow, Evidence, Policy } from "../types";
import { useData } from "../useData";

type Tab = "items" | "policy" | "docs";
const KIND_LABEL = { POLICY: "정책", MANUAL: "매뉴얼", FAQ: "FAQ" } as const;
const NOTE: Record<Tab, string> = {
  items: "어드민에서 상품이나 판매가를 보거나 바꾸는 API는 아직 없습니다.",
  policy:
    "여기서 저장한 값을 견적 계산에 쓰는 코드를 찾지 못했습니다. 저장한 값은 어드민 정책 화면에서만 다시 읽습니다. 실제 반영은 팀과 확인해야 합니다.",
  docs: "올린 문서는 이슈 처리 제안의 근거를 찾을 때 쓰입니다. 문서를 지우는 API는 없습니다.",
};
type Common = Pick<PageProps, "onError" | "toast">;

function PolicyTab({ onError, toast }: Common) {
  const { data, setData } = useData(() => api.get<Policy>("/api/admin/policy"), [], onError);
  const [edit, setEdit] = useState<PolicyDraft | null>(null);
  const [asking, setAsking] = useState<Policy | null>(null);
  const [message, setMessage] = useState("");
  if (!data) return <p className="empty">불러오는 중…</p>;
  const draft = edit ?? policyDraft(data);
  const change = (next: PolicyDraft) => {
    setEdit(next);
    setAsking(null);
    setMessage("");
  };

  function submit(event: FormEvent) {
    event.preventDefault();
    const { next, errors } = checkPolicy(draft);
    if (errors.length) {
      setMessage(errors.join(" / "));
      return;
    }
    if (!policyChanges(data!, next).length) {
      setMessage("바꾼 내용이 없습니다.");
      return;
    }
    setAsking(next);
    setMessage("");
  }
  async function save() {
    try {
      setData(await api.put<Policy>("/api/admin/policy", asking));
      setEdit(null);
      setAsking(null);
      setMessage("저장했습니다.");
      toast("판매 정책을 바꿨습니다.");
    } catch (e) {
      onError(e);
    }
  }
  return (
    <div className="pdgrid">
      <section className="box">
        <div className="slhead">
          <h2>판매 정책</h2>
        </div>
        <form onSubmit={submit} noValidate>
          <div className="pdfields">
            {POLICY_FIELDS.map((f) => (
              <label key={f.key}>
                {f.label}
                <span>
                  <input
                    inputMode="decimal"
                    value={draft.values[f.key]}
                    onChange={(e) =>
                      change({ ...draft, values: { ...draft.values, [f.key]: e.target.value } })
                    }
                  />
                  <i>{f.unit}</i>
                </span>
                <small>
                  {f.min.toLocaleString()}~{f.max.toLocaleString()}
                  {f.unit}
                  {f.key === "return_days" ? " (법정 7일 이상)" : ""}
                </small>
              </label>
            ))}
          </div>
          <fieldset className="pdcats">
            <legend>취급 분야</legend>
            {Object.entries(STOREFRONT_CATEGORY_LABEL[adminStorefront]).map(([key, label]) => (
              <label key={key}>
                <input
                  type="checkbox"
                  checked={draft.categories.includes(key)}
                  onChange={(e) =>
                    change({
                      ...draft,
                      categories: e.target.checked
                        ? [...draft.categories, key]
                        : draft.categories.filter((c) => c !== key),
                    })
                  }
                />{" "}
                {label}
              </label>
            ))}
          </fieldset>
          <div className="pdacts">
            {asking ? (
              <div className="pdconfirm">
                <b>아래 내용을 저장할까요?</b>
                <ul>
                  {policyChanges(data, asking).map(([name, before, after]) => (
                    <li key={name}>
                      {name}: {before} → <b>{after}</b>
                    </li>
                  ))}
                </ul>
                <button type="button" className="act go" onClick={save}>
                  저장 확정
                </button>{" "}
                <button type="button" className="act" onClick={() => setAsking(null)}>
                  취소
                </button>
              </div>
            ) : (
              <>
                <button type="submit" className="act go">
                  저장
                </button>{" "}
                <button
                  type="button"
                  className="act"
                  onClick={() => {
                    setEdit(null);
                    setMessage("");
                  }}
                >
                  되돌리기
                </button>
              </>
            )}
            <p className="msg" role="status">
              {message}
            </p>
          </div>
        </form>
      </section>
      <section className="box">
        <div className="slhead">
          <h2>저장된 값</h2>
        </div>
        <dl className="info pdsaved">
          {policyChanges(data).map(([name, value]) => (
            <div key={name} style={{ display: "contents" }}>
              <dt>{name}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      </section>
    </div>
  );
}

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
  const [tab, setTab] = useState<Tab>("policy");
  const { data, reload } = useData(
    () => api.get<DocumentRow[]>("/api/admin/documents"),
    [tick],
    onError,
  );
  return (
    <div className="v17 v2">
      <div className="cshead">
        <h1>상품·정책</h1>
        <Seg<Tab>
          label="상품·정책 종류"
          value={tab}
          onPick={setTab}
          options={[
            ["items", "상품"],
            ["policy", "판매 정책"],
            ["docs", `기업 문서 ${data?.length ?? ""}`],
          ]}
        />
      </div>
      <p className="stnote">{NOTE[tab]}</p>
      {tab === "policy" ? (
        <PolicyTab onError={onError} toast={toast} />
      ) : tab === "docs" ? (
        <DocsTab docs={data} reload={reload} onError={onError} toast={toast} />
      ) : (
        <section className="box">
          <p className="empty">
            <Chip tone="amber">화면 준비 중</Chip> 상품 목록은 API가 생긴 뒤에 넣습니다.
          </p>
        </section>
      )}
    </div>
  );
}
