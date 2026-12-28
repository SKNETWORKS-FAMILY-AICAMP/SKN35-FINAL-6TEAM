import { chooseShown, useScreenCommand, nextStep } from "../../chat/screenCommands";
import { useMemo, useState, type Dispatch } from "react";
import {
  costOf,
  roomInBudget,
  SORTS,
  sortCandidates,
  type Candidate,
  type Sort,
} from "../candidates";
import { colorText, seriesName, typeText, unfolds } from "../productText";
import { RoleIcon } from "../RoleIcon";
import {
  countOf,
  productPlacement,
  quoteOf,
  type ConsultAction,
  type ConsultState,
} from "../state";
import { BackStepButton } from "../StepNav";
import { ROLE_LABELS, sizeText, won, type Product, type Role } from "../types";
import { StepHeading } from "./fields";

export type Shelf =
  | { status: "loading" }
  | { status: "failed"; message: string }
  | { status: "ready"; candidates: Candidate[] };

const PAGE = 12;
/** 이보다 많으면 찾기 칸을 보인다 */
const SEARCH_FROM = 24;

const searchText = (product: Product) =>
  [product.name, typeText(product), colorText(product.color), product.color, product.sku]
    .join(" ")
    .toLowerCase();

/** 상품 사진. 판매처 주소라 끊기면 종류 그림을 대신 둔다 */
/** 상품 사진. 없거나 못 불러오면 종류 그림. compact 면 "사진 없음" 글자를 빼고 그림만 */
export function ProductPhoto({
  product,
  compact = false,
}: {
  product: Product;
  compact?: boolean;
}) {
  const [failed, setFailed] = useState<string | null>(null);
  const src = product.image_url;
  return (
    <span className="ic-photo" data-empty={!src || failed === src ? "" : undefined}>
      {src && failed !== src ? (
        <img
          src={src}
          alt=""
          width={132}
          height={132}
          loading="lazy"
          decoding="async"
          referrerPolicy="no-referrer"
          onError={() => setFailed(src)}
        />
      ) : (
        <>
          <RoleIcon role={product.role} />
          {!compact && <small>사진 없음</small>}
        </>
      )}
    </span>
  );
}

const FIT_TEXT = {
  fits: "들어가요",
  blocked: "빈 자리 없음",
  tall: "천장보다 높음",
  unknown: "크기 정보 없음",
} as const;

function CandidateCard({
  candidate,
  evidence,
  state,
  onPick,
  onDrop,
  onPeek,
}: {
  candidate: Candidate;
  evidence?: string;
  state: ConsultState;
  onPick: (product: Product) => void;
  onDrop: (role: Role) => void;
  onPeek: (product: Product | null) => void;
}) {
  const { product, fit } = candidate;
  const picked = state.picks[product.role]?.sku === product.sku;
  const left = roomInBudget(state, product);
  const cost = costOf(state, product);
  const pieces = countOf(state, product.role);
  const over = left !== null && cost > left ? cost - left : 0;
  const soldOut = product.stock === 0;
  const placement = productPlacement(product);
  const title = `${seriesName(product)} ${typeText(product)}`;
  return (
    <li
      className="ic-card"
      data-testid="candidate"
      data-picked={picked ? "" : undefined}
      onPointerEnter={(event) => event.pointerType === "mouse" && onPeek(product)}
      onPointerLeave={() => onPeek(null)}
      onFocus={() => onPeek(product)}
      onBlur={() => onPeek(null)}
    >
      <ProductPhoto product={product} />
      <div className="ic-card-copy">
        <h3 title={product.name}>
          {seriesName(product)}
          <span>{typeText(product)}</span>
        </h3>
        {evidence && <p className="ic-note">상담 추천 · {evidence}</p>}
        <p className="ic-size">{placement ? sizeText(placement) : "크기 정보 없음"}</p>
        <p className="ic-meta">
          <span title={product.color}>{colorText(product.color)}</span>
          {product.source_url && (
            <a href={product.source_url} target="_blank" rel="noreferrer">
              IKEA 상품 보기
            </a>
          )}
        </p>
        {unfolds(product) && <p className="ic-note">펼치면 더 커집니다. 접은 크기로 놓았어요.</p>}
      </div>
      <div className="ic-card-side">
        <span className="ic-fit" data-fit={fit}>
          {FIT_TEXT[fit]}
        </span>
        <strong>{won(product.price)}</strong>
        {pieces > 1 && (
          <small className="ic-times">
            × {pieces} = {won(cost)}
          </small>
        )}
        {over > 0 && <small className="ic-over">예산보다 {won(over)} 많음</small>}
        {soldOut && <small className="ic-over">재고 없음</small>}
        <button
          type="button"
          className={`pc-button ${picked ? "pc-secondary" : "pc-primary"}`}
          aria-pressed={picked}
          aria-label={`${title} ${picked ? "선택 취소" : "선택"}`}
          disabled={!picked && (soldOut || fit === "unknown")}
          onClick={() => (picked ? onDrop(product.role) : onPick(product))}
        >
          {picked ? "선택함" : "선택"}
        </button>
      </div>
    </li>
  );
}

export function PickStep({
  state,
  dispatch,
  role,
  suggested,
  onRole,
  shelf,
  onPick,
  onPeek,
  onRetry,
}: {
  state: ConsultState;
  dispatch: Dispatch<ConsultAction>;
  role: Role;
  suggested: Product[];
  onRole: (role: Role) => void;
  shelf: Shelf;
  onPick: (product: Product) => void;
  onPeek: (product: Product | null) => void;
  onRetry: () => void;
}) {
  const [sort, setSort] = useState<Sort>("fit");
  const [affordable, setAffordable] = useState(false);
  const [page, setPage] = useState({ role, count: PAGE });
  const count = page.role === role ? page.count : PAGE;
  const [search, setSearch] = useState({ role, text: "" });
  const query = search.role === role ? search.text.trim().toLowerCase() : "";
  const candidates = shelf.status === "ready" ? shelf.candidates : null;
  const sorted = useMemo(
    () =>
      sortCandidates(
        (candidates ?? []).filter(({ product }) => {
          const left = roomInBudget(state, product);
          return (
            (!affordable || left === null || costOf(state, product) <= left) &&
            (!query || searchText(product).includes(query))
          );
        }),
        sort,
      ),
    [candidates, affordable, query, sort, state],
  );
  const recommended = suggested.find((p) => p.role === role);
  const shown =
    sort === "fit" && recommended
      ? [
          ...sorted.filter((c) => c.product.sku === recommended.sku),
          ...sorted.filter((c) => c.product.sku !== recommended.sku),
        ]
      : sorted;
  const priceNote = candidates?.[0]?.product.price_note;
  const fitting = candidates?.filter((item) => item.fit === "fits").length ?? 0;
  const quote = quoteOf(state);
  const label = ROLE_LABELS[role];
  const nextRole = quote.missing.find((other) => other !== role) ?? null;

  function advance() {
    if (nextRole) onRole(nextRole);
    else dispatch({ type: "GO", step: "place" });
  }
  function pickAndAdvance(product: Product) {
    onPick(product);
    advance();
  }
  useScreenCommand(
    (text) => {
      const named = suggested.filter(
        (p) =>
          text.includes(`추천한 ${ROLE_LABELS[p.role]}`) ||
          text.includes(`추천 ${ROLE_LABELS[p.role]}`) ||
          text.toLowerCase().includes(seriesName(p).toLowerCase()),
      );
      if (named.length === 1) {
        const product = named[0];
        const choice = chooseShown(
          text,
          named,
          (p) => p.name,
          (p) => {
            if (!productPlacement(p) || p.stock === 0) return "상품의 재고와 치수를 확인해 주세요.";
            onPick(p);
            return `${p.name} 선택`;
          },
          ROLE_LABELS[product.role],
          () => true,
        );
        if (choice !== undefined) return choice;
      }
      if ((nextStep.test(text) || text === "배치 확인하기") && state.picks[role]) {
        advance();
        return "선택한 가구를 반영했습니다.";
      }
      if (shelf.status === "failed" && text === "다시 불러오기") {
        onRetry();
        return "상품을 다시 요청했습니다.";
      }
      if (!candidates) return;
      if (/^(?:상품|후보)?\s*더\s*(?:보기|보여\s*줘)$/.test(text)) {
        setPage({ role, count: count + PAGE });
        return "상품 목록을 확인해 주세요.";
      }
      const visible = shown.slice(0, count);

      return chooseShown(
        text,
        visible,
        (c) => [c.product.name, seriesName(c.product) + " " + typeText(c.product)].join(" "),
        (c) => {
          if (c.product.stock === 0 || c.fit === "unknown")
            return "재고와 크기를 확인할 수 있는 가구를 골라 주세요.";
          pickAndAdvance(c.product);
          return c.product.name + " 선택";
        },
        label,
        (c) => c.fit === "fits" && suggested.some((p) => p.sku === c.product.sku),
        true,
      );
    },
    true,
    [role, ...shown.slice(0, count).map((c) => c.product.sku), ...suggested.map((p) => p.sku)].join(
      "|",
    ),
  );
  return (
    <div className="ic-step">
      <StepHeading
        title={`${label} 고르기${countOf(state, role) > 1 ? ` · ${countOf(state, role)}개` : ""}`}
      >
        <span className="ic-hover-only">
          상품에 마우스를 올리면 방에 실제 크기로 비쳐 보입니다.{" "}
        </span>
        선택하면 실제 크기로 방에 놓입니다.
      </StepHeading>

      <div className="ic-tabs" role="tablist" aria-label="가구 종류">
        {state.buy.map((item) => (
          <button
            key={item}
            type="button"
            role="tab"
            aria-selected={item === role}
            onClick={() => onRole(item)}
          >
            <RoleIcon role={item} />
            {ROLE_LABELS[item]}
            <small>{state.picks[item] ? "골랐어요" : "고르기 전"}</small>
          </button>
        ))}
      </div>

      {shelf.status === "loading" && (
        <p className="pc-loading" role="status">
          {label} 상품을 불러오고 있습니다.
        </p>
      )}
      {shelf.status === "failed" && (
        <div className="pc-empty" role="alert">
          <h2>상품을 불러오지 못했습니다</h2>
          <p>{shelf.message}</p>
          <button type="button" className="pc-button pc-secondary" onClick={onRetry}>
            다시 불러오기
          </button>
        </div>
      )}
      {candidates && (
        <>
          <div className="ic-toolbar">
            <p role="status">
              {label} {candidates.length}개 가운데 <strong>{fitting}개</strong>가 지금 방에
              들어갑니다.
            </p>
            {candidates.length > SEARCH_FROM && (
              <input
                type="search"
                className="ic-search"
                aria-label={`${label} 이름이나 색으로 찾기`}
                placeholder="이름이나 색으로 찾기"
                value={search.role === role ? search.text : ""}
                onChange={(event) => setSearch({ role, text: event.target.value })}
              />
            )}
            <label className="ic-sort">
              <span>정렬</span>
              <select value={sort} onChange={(event) => setSort(event.target.value as Sort)}>
                {Object.entries(SORTS).map(([value, text]) => (
                  <option key={value} value={value}>
                    {text}
                  </option>
                ))}
              </select>
            </label>
            {state.budget !== null && (
              <label className="ic-check">
                <input
                  type="checkbox"
                  checked={affordable}
                  onChange={(event) => setAffordable(event.target.checked)}
                />
                남은 예산 안에서만
              </label>
            )}
          </div>
          {shown.length ? (
            <ul className="ic-cards">
              {shown.slice(0, count).map((candidate) => (
                <CandidateCard
                  key={candidate.product.sku}
                  candidate={candidate}
                  evidence={
                    candidate.product.sku === recommended?.sku
                      ? state.recommendedSources?.find((s) => s.url === recommended.source_url)
                          ?.text || "예산·방 조건에 맞는 상품"
                      : undefined
                  }
                  state={state}
                  onPick={pickAndAdvance}
                  onDrop={(dropped) => dispatch({ type: "DROP", role: dropped })}
                  onPeek={onPeek}
                />
              ))}
            </ul>
          ) : (
            <div className="pc-empty">
              <h2>
                {!candidates.length
                  ? `${label} 상품이 없습니다`
                  : query
                    ? "찾는 상품이 없습니다"
                    : "예산 안에 드는 상품이 없습니다"}
              </h2>
              <p>
                {!candidates.length
                  ? "이 판매점 목록에 아직 없습니다. 다른 종류를 먼저 골라 주세요."
                  : query
                    ? "다른 이름이나 색으로 찾아 주세요."
                    : "예산을 올리거나 다른 종류에서 더 낮은 가격을 골라 주세요."}
              </p>
              {candidates.length > 0 && (
                <button
                  type="button"
                  className="pc-button pc-secondary"
                  onClick={() => {
                    setAffordable(false);
                    setSearch({ role, text: "" });
                  }}
                >
                  전체 보기
                </button>
              )}
            </div>
          )}
          {shown.length > count && (
            <button
              type="button"
              className="pc-button pc-secondary ic-more"
              onClick={() => setPage({ role, count: count + PAGE })}
            >
              {shown.length - count}개 더 보기
            </button>
          )}
          {priceNote && <p className="pc-fineprint">{priceNote}</p>}
        </>
      )}

      <div className="ic-actions ic-sum">
        <BackStepButton state={state} dispatch={dispatch} />
        <p>
          고른 가구 {quote.lines.reduce((sum, line) => sum + line.quantity, 0)}개{" "}
          <strong>{won(quote.total)}</strong>
          {quote.left !== null && quote.lines.length > 0 && (
            <span data-over={quote.left < 0 ? "" : undefined}>
              {quote.left < 0
                ? `예산보다 ${won(-quote.left)} 많음`
                : `예산에서 ${won(quote.left)} 남음`}
            </span>
          )}
        </p>
        {nextRole && state.picks[role] ? (
          <button type="button" className="pc-button pc-primary" onClick={() => onRole(nextRole)}>
            {ROLE_LABELS[nextRole]} 고르기
          </button>
        ) : (
          <button
            type="button"
            className="pc-button pc-primary"
            disabled={!quote.lines.length}
            onClick={() => dispatch({ type: "GO", step: "place" })}
          >
            배치 확인하기
          </button>
        )}
      </div>
    </div>
  );
}
