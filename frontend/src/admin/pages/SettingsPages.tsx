import { useState } from "react";
import type { AdminDomain } from "../../features/pc-consult/seller/adminSession";
import { sendAdmin } from "../api/transport";
import { useAdminResource } from "../api/useAdminResource";
import { useSubmit } from "../api/useSubmit";
import { Panel, ResourceView, StatusText } from "../components/AdminParts";
import { ConfirmBox, Field, UnavailableNote } from "../components/Kit";
import type {
  CompanyDocument,
  CompanyDocumentDetail,
  DocumentSaveIn,
  DocumentSearchHit,
  PolicyUpdateIn,
  PolicyValues,
  SalesPolicy,
} from "../contracts";
import { categoryLabel, type AdminDomainConfig } from "../domain/adminDomains";
import { formatCount, formatDateTime } from "../format";
import { DOC_KIND, INDEX_STATUS } from "./statusText";

/* ── 판매 정책 ─────────────────────────────────────────────────────── */

type NumberKey = Exclude<keyof PolicyValues, "categories">;

const FIELDS: {
  key: NumberKey;
  label: string;
  unit: string;
  min: number;
  max: number;
  hint?: string;
}[] = [
  { key: "shipping_fee", label: "기본 배송비", unit: "원", min: 0, max: 100_000 },
  { key: "free_shipping_threshold", label: "무료 배송 기준", unit: "원", min: 0, max: 100_000_000 },
  { key: "assembly_fee", label: "", unit: "원", min: 0, max: 1_000_000 },
  { key: "discount_rate", label: "할인율", unit: "%", min: 0, max: 50, hint: "소수 첫째 자리까지" },
  { key: "quote_valid_days", label: "견적 유효기간", unit: "일", min: 1, max: 90 },
  {
    key: "return_days",
    label: "반품 가능 기간",
    unit: "일",
    min: 7,
    max: 90,
    hint: "법정 7일 이상",
  },
];

const fieldLabel = (key: NumberKey | "categories", config: AdminDomainConfig) =>
  key === "assembly_fee"
    ? config.terms.assemblyFee
    : (FIELDS.find((field) => field.key === key)?.label ?? "취급 분야");

const toForm = (values: PolicyValues) =>
  Object.fromEntries(
    FIELDS.map(({ key }) => [
      key,
      key === "discount_rate" ? String(+(values[key] * 100).toFixed(1)) : String(values[key]),
    ]),
  ) as Record<NumberKey, string>;

const display = (
  key: NumberKey | "categories",
  value: number | string[],
  config: AdminDomainConfig,
) => {
  if (key === "categories")
    return (value as string[]).map((code) => categoryLabel(config, code)).join(", ");
  const field = FIELDS.find((item) => item.key === key)!;
  const number =
    key === "discount_rate" ? +((value as number) * 100).toFixed(1) : (value as number);
  return `${number.toLocaleString("ko-KR")}${field.unit}`;
};

export function PolicyPage({
  domain,
  config,
  onAccessLost,
}: {
  domain: AdminDomain;
  config: AdminDomainConfig;
  onAccessLost: (status: number) => void;
}) {
  const policy = useAdminResource<SalesPolicy>(domain, "/policy", { onAccessLost });
  return (
    <div className="adm-page">
      <header className="adm-page-head">
        <h2>판매 정책</h2>
        <p>
          배송비, {config.terms.assemblyFee}, 할인, 유효기간, 반품 기간, 취급 분야를 정합니다. 바꾼
          값은 다음 견적부터 적용됩니다.
        </p>
      </header>
      <ResourceView
        state={policy.state}
        onRetry={policy.reload}
        unavailable={
          <UnavailableNote
            what="정책을 저장하는 서버 기능이 아직 연결되지 않았습니다. 지금 견적은 상품 가격의 합계만 씁니다."
            hash={`#admin-${domain}/policy`}
          />
        }
      >
        {(data) => (
          <PolicyForm
            domain={domain}
            config={config}
            policy={data}
            onAccessLost={onAccessLost}
            onSaved={policy.reload}
          />
        )}
      </ResourceView>
    </div>
  );
}

function PolicyForm({
  domain,
  config,
  policy,
  onAccessLost,
  onSaved,
}: {
  domain: AdminDomain;
  config: AdminDomainConfig;
  policy: SalesPolicy;
  onAccessLost: (status: number) => void;
  onSaved: () => void;
}) {
  const [form, setForm] = useState(() => toForm(policy.values));
  const [categories, setCategories] = useState(policy.values.categories);
  const [errors, setErrors] = useState<Partial<Record<NumberKey | "categories", string>>>({});
  const [review, setReview] = useState<{
    values: PolicyValues;
    changes: { label: string; from: string; to: string }[];
  } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const submit = useSubmit(onAccessLost);

  function edit(key: NumberKey, value: string) {
    setForm({ ...form, [key]: value });
    setReview(null);
    setNotice(null);
  }

  function check() {
    const next: typeof errors = {};
    const values = { categories } as PolicyValues;
    for (const field of FIELDS) {
      const raw = form[field.key].trim();
      const number = Number(raw);
      const ok =
        raw !== "" &&
        Number.isFinite(number) &&
        number >= field.min &&
        number <= field.max &&
        (field.key === "discount_rate" ? /^\d+(\.\d)?$/.test(raw) : /^\d+$/.test(raw));
      if (!ok)
        next[field.key] =
          `${field.min.toLocaleString("ko-KR")}~${field.max.toLocaleString("ko-KR")}${field.unit} 사이로 입력해 주세요.`;
      else values[field.key] = field.key === "discount_rate" ? number / 100 : number;
    }
    if (!categories.length) next.categories = "취급 분야를 하나 이상 골라 주세요.";
    setErrors(next);
    if (Object.keys(next).length) return;
    const changes = [
      ...FIELDS.filter((field) => values[field.key] !== policy.values[field.key]).map((field) => ({
        label: fieldLabel(field.key, config),
        from: display(field.key, policy.values[field.key], config),
        to: display(field.key, values[field.key], config),
      })),
      ...(JSON.stringify([...categories].sort()) !==
      JSON.stringify([...policy.values.categories].sort())
        ? [
            {
              label: "취급 분야",
              from: display("categories", policy.values.categories, config),
              to: display("categories", categories, config),
            },
          ]
        : []),
    ];
    if (!changes.length) {
      setNotice("바꾼 내용이 없습니다.");
      return;
    }
    setReview({ values, changes });
  }

  async function save() {
    if (!review) return;
    const body: PolicyUpdateIn = { values: review.values, expected_version: policy.version };
    const result = await submit.run(
      () => sendAdmin<SalesPolicy>(domain, "/policy", "PATCH", body),
      {
        409: "다른 관리자가 먼저 정책을 바꿨습니다. 최신 정책을 다시 읽었습니다. 저장을 다시 누르면 최신 값과 비교해 보여 드립니다.",
      },
    );
    setReview(null);
    if (result.ok) {
      setNotice(`v${result.data.version} 으로 저장했습니다.`);
      onSaved();
    } else {
      setNotice(result.message);
      onSaved();
    }
  }

  return (
    <div className="adm-desk">
      <div className="adm-desk-main">
        {!policy.applied_to_quotes && (
          <div className="adm-callout" role="note">
            <StatusText tone="attn">저장만 되고 견적 계산에는 아직 쓰이지 않습니다</StatusText>
            <p>
              지금 견적은 상품 가격의 합계만 씁니다. 견적 계산이 이 정책을 읽도록 연결되면 이 안내가
              사라집니다.
            </p>
          </div>
        )}
        <Panel
          title="정책 값"
          meta={`v${policy.version} · ${formatDateTime(policy.effective_at)} 적용`}
        >
          <form
            className="adm-form"
            onSubmit={(event) => {
              event.preventDefault();
              check();
            }}
          >
            <div className="adm-form-grid">
              {FIELDS.map((field) => (
                <Field
                  key={field.key}
                  label={`${fieldLabel(field.key, config)} (${field.unit})`}
                  hint={field.hint}
                  error={errors[field.key]}
                >
                  {(props) => (
                    <input
                      {...props}
                      inputMode={field.key === "discount_rate" ? "decimal" : "numeric"}
                      value={form[field.key]}
                      onChange={(event) => edit(field.key, event.target.value)}
                    />
                  )}
                </Field>
              ))}
            </div>
            <fieldset className="adm-checks-grid">
              <legend>취급 분야</legend>
              {config.categories.map((category) => (
                <label key={category.code}>
                  <input
                    type="checkbox"
                    checked={categories.includes(category.code)}
                    onChange={(event) => {
                      setCategories(
                        event.target.checked
                          ? [...categories, category.code]
                          : categories.filter((code) => code !== category.code),
                      );
                      setReview(null);
                    }}
                  />
                  {category.label}
                </label>
              ))}
              {errors.categories && (
                <p className="adm-error" role="alert">
                  {errors.categories}
                </p>
              )}
            </fieldset>
            {review ? (
              <ConfirmBox
                title="이 내용으로 저장할까요?"
                confirmLabel="저장 확정"
                busy={submit.pending}
                onConfirm={() => void save()}
                onCancel={() => setReview(null)}
              >
                <ul className="adm-reasons">
                  {review.changes.map((change) => (
                    <li key={change.label}>
                      <strong>{change.label}</strong> {change.from} → {change.to}
                    </li>
                  ))}
                </ul>
              </ConfirmBox>
            ) : (
              <div className="adm-actions">
                <button type="submit" className="adm-button adm-primary">
                  저장
                </button>
                <button
                  type="button"
                  className="adm-button"
                  onClick={() => {
                    setForm(toForm(policy.values));
                    setCategories(policy.values.categories);
                    setErrors({});
                    setNotice(null);
                  }}
                >
                  되돌리기
                </button>
              </div>
            )}
            {notice && (
              <p className="adm-state" role={submit.error ? "alert" : "status"}>
                {notice}
              </p>
            )}
          </form>
        </Panel>
      </div>
      <aside className="adm-desk-side" aria-label="정책 변경 기록">
        <Panel title="변경 기록">
          {policy.history.length === 0 ? (
            <p className="adm-state">변경 기록이 없습니다.</p>
          ) : (
            <ol className="adm-history">
              {policy.history.map((entry) => (
                <li key={entry.version}>
                  <span className="adm-history-time">{formatDateTime(entry.at)}</span>
                  <span>
                    <strong>v{entry.version}</strong> {entry.who}
                    {entry.changes.map((change) => (
                      <span key={change.field} className="adm-history-change">
                        {fieldLabel(change.field, config)} {change.from} → {change.to}
                      </span>
                    ))}
                  </span>
                </li>
              ))}
            </ol>
          )}
        </Panel>
      </aside>
    </div>
  );
}

/* ── 기업 문서 ─────────────────────────────────────────────────────── */

export function DocumentsPage({
  domain,
  onAccessLost,
}: {
  domain: AdminDomain;
  onAccessLost: (status: number) => void;
}) {
  const list = useAdminResource<CompanyDocument[]>(domain, "/documents", {
    onAccessLost,
    pollMs: 20_000,
  });
  const [selected, setSelected] = useState<string | null>(null);
  const [editing, setEditing] = useState<CompanyDocumentDetail | "new" | null>(null);
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  return (
    <div className="adm-page adm-page-wide">
      <header className="adm-page-head">
        <h2>기업 문서</h2>
        <p>
          정책, 매뉴얼, 자주 묻는 질문, 제조사 근거를 올립니다. 올린 문서는 색인이 끝나야 상담에서
          근거로 찾습니다.
        </p>
      </header>
      <ResourceView
        state={list.state}
        onRetry={list.reload}
        unavailable={
          <UnavailableNote
            what="문서 등록과 색인 상태를 보여 주는 서버 기능이 아직 연결되지 않았습니다."
            hash={`#admin-${domain}/documents`}
          />
        }
      >
        {(rows) => {
          const currentId = selected ?? rows[0]?.document_id ?? null;
          return (
            <>
              <Panel title="문서 찾아보기" meta="상담에서 근거로 찾는 것과 같은 문단">
                <form
                  className="adm-inline-form"
                  role="search"
                  onSubmit={(event) => {
                    event.preventDefault();
                    setSearch(query.trim());
                  }}
                >
                  <label>
                    검색어
                    <input
                      value={query}
                      onChange={(event) => setQuery(event.target.value)}
                      placeholder="예: 반품, 배송비"
                    />
                  </label>
                  <button type="submit" className="adm-button" disabled={query.trim().length < 2}>
                    찾기
                  </button>
                </form>
                {search && (
                  <SearchResults
                    domain={domain}
                    query={search}
                    onAccessLost={onAccessLost}
                    onOpen={setSelected}
                  />
                )}
              </Panel>
              <div className="adm-desk2">
                <Panel
                  title="문서"
                  className="adm-list-panel"
                  meta={
                    <button type="button" className="adm-link" onClick={() => setEditing("new")}>
                      새 문서
                    </button>
                  }
                >
                  <ul className="adm-rows" aria-label="문서 목록">
                    {rows.map((doc) => (
                      <li key={doc.document_id}>
                        <button
                          type="button"
                          aria-current={doc.document_id === currentId ? "true" : undefined}
                          onClick={() => {
                            setSelected(doc.document_id);
                            setEditing(null);
                          }}
                        >
                          <span className="adm-row-top">
                            <StatusText tone={INDEX_STATUS[doc.index_status].tone}>
                              {INDEX_STATUS[doc.index_status].text}
                            </StatusText>
                            <span className="adm-row-time">v{doc.version}</span>
                          </span>
                          <span className="adm-row-main">{doc.title}</span>
                          <span className="adm-row-sub">
                            {DOC_KIND[doc.kind]} · 문단 {doc.chunks} · 답변 근거{" "}
                            {formatCount(doc.cited_in_answers)}회
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </Panel>
                {editing ? (
                  <DocumentEditor
                    key={editing === "new" ? "new" : `${editing.document_id}-${editing.version}`}
                    domain={domain}
                    doc={editing === "new" ? null : editing}
                    onAccessLost={onAccessLost}
                    onClose={(id) => {
                      setEditing(null);
                      if (id) setSelected(id);
                      list.reload();
                    }}
                  />
                ) : currentId ? (
                  <DocumentDetail
                    key={currentId}
                    domain={domain}
                    documentId={currentId}
                    onAccessLost={onAccessLost}
                    onEdit={setEditing}
                  />
                ) : (
                  <section className="adm-panel adm-detail-empty" aria-label="문서 내용">
                    <p className="adm-state">등록된 문서가 없습니다. 새 문서를 올려 주세요.</p>
                  </section>
                )}
              </div>
            </>
          );
        }}
      </ResourceView>
    </div>
  );
}

function SearchResults({
  domain,
  query,
  onAccessLost,
  onOpen,
}: {
  domain: AdminDomain;
  query: string;
  onAccessLost: (status: number) => void;
  onOpen: (id: string) => void;
}) {
  const hits = useAdminResource<DocumentSearchHit[]>(
    domain,
    `/documents/search?q=${encodeURIComponent(query)}`,
    { onAccessLost },
  );
  return (
    <ResourceView
      state={hits.state}
      onRetry={hits.reload}
      unavailable={<p className="adm-state">문서 검색 기능이 아직 없습니다.</p>}
    >
      {(rows) =>
        rows.length === 0 ? (
          <p className="adm-state">
            '{query}' 가 들어간 문단이 없습니다. 이 질문에는 상담이 문서 근거를 찾지 못합니다.
          </p>
        ) : (
          <ol className="adm-hits">
            {rows.map((hit) => (
              <li key={`${hit.document_id}-${hit.passage_index}`}>
                <button type="button" className="adm-link" onClick={() => onOpen(hit.document_id)}>
                  {hit.title} · 문단 {hit.passage_index}
                </button>
                <p>{hit.text}</p>
              </li>
            ))}
          </ol>
        )
      }
    </ResourceView>
  );
}

function DocumentDetail({
  domain,
  documentId,
  onAccessLost,
  onEdit,
}: {
  domain: AdminDomain;
  documentId: string;
  onAccessLost: (status: number) => void;
  onEdit: (doc: CompanyDocumentDetail) => void;
}) {
  const doc = useAdminResource<CompanyDocumentDetail>(domain, `/documents/${documentId}`, {
    onAccessLost,
  });
  return (
    <section className="adm-panel adm-detail" aria-label="문서 내용">
      <ResourceView
        state={doc.state}
        onRetry={doc.reload}
        unavailable={<p className="adm-state">문서를 찾을 수 없습니다.</p>}
      >
        {(data) => (
          <>
            <header className="adm-panel-head">
              <h3>{data.title}</h3>
              <button type="button" className="adm-link" onClick={() => onEdit(data)}>
                고치기
              </button>
            </header>
            <div className="adm-panel-body adm-detail-body">
              <p className="adm-detail-line">
                <span className="adm-tag">{DOC_KIND[data.kind]}</span>
                <StatusText tone={INDEX_STATUS[data.index_status].tone}>
                  {INDEX_STATUS[data.index_status].text}
                </StatusText>
                <span>
                  v{data.version} · {formatDateTime(data.updated_at)}
                </span>
              </p>
              {data.index_status !== "indexed" && (
                <p className="adm-stale" role="status">
                  {data.index_status === "failed"
                    ? "색인에 실패해서 상담이 이 문서를 근거로 찾지 못합니다. 문서를 다시 저장해 주세요."
                    : "색인이 끝나기 전이라 상담이 아직 이 문서를 근거로 찾지 못합니다."}
                </p>
              )}
              <h4>문단 {data.passages.length}개</h4>
              {data.passages.length === 0 ? (
                <p className="adm-state">나눈 문단이 아직 없습니다.</p>
              ) : (
                <ol className="adm-passages">
                  {data.passages.map((passage) => (
                    <li key={passage.index}>
                      <span className="adm-num">{passage.index}</span>
                      <p>{passage.text}</p>
                    </li>
                  ))}
                </ol>
              )}
            </div>
          </>
        )}
      </ResourceView>
    </section>
  );
}

function DocumentEditor({
  domain,
  doc,
  onAccessLost,
  onClose,
}: {
  domain: AdminDomain;
  doc: CompanyDocumentDetail | null;
  onAccessLost: (status: number) => void;
  onClose: (savedId: string | null) => void;
}) {
  const [title, setTitle] = useState(doc?.title ?? "");
  const [kind, setKind] = useState<CompanyDocument["kind"]>(doc?.kind ?? "policy");
  const [body, setBody] = useState(
    doc ? doc.passages.map((passage) => passage.text).join("\n\n") : "",
  );
  const [errors, setErrors] = useState<{ title?: string; body?: string }>({});
  const submit = useSubmit(onAccessLost);

  async function save() {
    const next: typeof errors = {};
    if (!title.trim()) next.title = "제목을 입력해 주세요.";
    if (body.trim().length < 20 || body.length > 60_000)
      next.body = "본문은 20자 이상 60,000자 이하로 입력해 주세요.";
    setErrors(next);
    if (Object.keys(next).length) return;
    const payload: DocumentSaveIn = {
      title: title.trim(),
      kind,
      body,
      expected_version: doc?.version,
    };
    const result = await submit.run(
      () =>
        doc
          ? sendAdmin<CompanyDocumentDetail>(
              domain,
              `/documents/${doc.document_id}`,
              "PATCH",
              payload,
            )
          : sendAdmin<CompanyDocumentDetail>(domain, "/documents", "POST", payload),
      {
        409: "다른 관리자가 이 문서를 먼저 고쳤습니다. 쓴 내용은 그대로 두었습니다. 내용을 복사해 두고 취소한 뒤 최신 판을 열어 다시 고쳐 주세요.",
      },
    );
    if (result.ok) onClose(result.data.document_id);
  }

  return (
    <section className="adm-panel adm-detail" aria-label={doc ? "문서 고치기" : "새 문서"}>
      <header className="adm-panel-head">
        <h3>{doc ? `문서 고치기 (v${doc.version} → v${doc.version + 1})` : "새 문서"}</h3>
      </header>
      <div className="adm-panel-body">
        <form
          className="adm-form"
          onSubmit={(event) => {
            event.preventDefault();
            void save();
          }}
        >
          <Field label="제목" error={errors.title}>
            {(props) => (
              <input
                {...props}
                maxLength={200}
                value={title}
                onChange={(event) => setTitle(event.target.value)}
              />
            )}
          </Field>
          <Field label="종류">
            {(props) => (
              <select
                {...props}
                value={kind}
                onChange={(event) => setKind(event.target.value as CompanyDocument["kind"])}
              >
                {Object.entries(DOC_KIND).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field
            label="본문"
            hint="빈 줄과 '##' 제목에서 문단을 나눕니다. 한 문단은 600자 안쪽입니다."
            error={errors.body}
          >
            {(props) => (
              <textarea
                {...props}
                rows={12}
                value={body}
                onChange={(event) => setBody(event.target.value)}
              />
            )}
          </Field>
          <div className="adm-actions">
            <button type="submit" className="adm-button adm-primary" disabled={submit.pending}>
              {submit.pending ? "저장 중" : "저장"}
            </button>
            <button type="button" className="adm-button" onClick={() => onClose(null)}>
              취소
            </button>
          </div>
          {submit.error && (
            <p className="adm-error" role="alert">
              {submit.error}
            </p>
          )}
          <p className="adm-small">
            저장하면 색인을 다시 만듭니다. 색인이 끝날 때까지 상담은 이전 판을 근거로 씁니다.
          </p>
        </form>
      </div>
    </section>
  );
}
