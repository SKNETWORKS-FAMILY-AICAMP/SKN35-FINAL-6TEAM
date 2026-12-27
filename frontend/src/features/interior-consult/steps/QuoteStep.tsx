import { approval, payment, useScreenCommand } from "../../chat/screenCommands";
import { useRef, useState, type Dispatch } from "react";
import { Modal } from "../../pc-consult/components/ui";
import { SourceError, type InteriorSource, type PurchaseInput } from "../data/source";
import { passText, type Verdict } from "../arrange";
import { PlanSketch } from "../PlanSketch";
import { colorText, seriesName, typeText, unfolds } from "../productText";
import { newId, quoteOf, type ConsultAction, type ConsultState } from "../state";
import { BackStepButton } from "../StepNav";
import { cm, ROLE_LABELS, ROLES, sizeText, won } from "../types";
import { StepHeading } from "./fields";
import { ProductPhoto } from "./PickStep";

const dateTime = new Intl.DateTimeFormat("ko-KR", { dateStyle: "long", timeStyle: "short" });

export function QuoteStep({
  state,
  dispatch,
  verdict,
  companyName,
  example,
  onConfirm,
  purchase,
  confirm,
  onExpired,
  onHome,
  onRefresh,
}: {
  state: ConsultState;
  dispatch: Dispatch<ConsultAction>;
  verdict: Verdict;
  companyName: string;
  example: boolean;
  onConfirm: (id: string) => boolean;
  confirm: InteriorSource["confirm"];
  purchase: InteriorSource["purchase"];
  onExpired: () => void;
  onHome: () => void;
  onRefresh: () => void;
}) {
  const [dialog, setDialog] = useState<"pay" | "success" | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [stale, setStale] = useState(false);
  const submitting = useRef(false);
  const quote = quoteOf(state);
  const eligible =
    !!state.quoteId && quote.lines.length > 0 && quote.missing.length === 0 && !verdict.blocked;
  function input(quoteId: string): PurchaseInput {
    return {
      session_id: state.sessionId,
      quote_id: quoteId,
      room_mm: [state.room.width, state.room.depth],
      items: quote.lines.map(({ role, product, quantity }) => ({
        role,
        sku: product.sku,
        unit_price: product.price,
        quantity,
      })),
    };
  }
  async function approve() {
    if (submitting.current) return;
    submitting.current = true;
    setPending(true);
    setError("");
    setStale(false);
    try {
      const id = newId();
      return onConfirm(confirm ? await confirm(input(id)) : id)
        ? "견적을 확인했습니다."
        : "구성이 바뀌었습니다. 현재 견적을 다시 확인해 주세요.";
    } catch (failure) {
      if (failure instanceof SourceError && failure.status === 401) return onExpired();
      setStale(failure instanceof SourceError && failure.status === 409);
      setError(failure instanceof Error ? failure.message : "견적을 확인하지 못했습니다.");
    } finally {
      submitting.current = false;
      setPending(false);
    }
  }
  async function pay() {
    if (!eligible || !state.quoteId || submitting.current) return;
    submitting.current = true;
    setPending(true);
    setError("");
    try {
      if (purchase) await purchase(input(state.quoteId));
      setDialog("success");
      return "모의 결제가 완료되었습니다.";
    } catch (failure) {
      if (failure instanceof SourceError && failure.status === 401) return onExpired();
      setStale(failure instanceof SourceError && failure.status === 409);
      setError(failure instanceof Error ? failure.message : "구매 내역을 저장하지 못했습니다.");
    } finally {
      submitting.current = false;
      setPending(false);
    }
  }
  useScreenCommand(
    (text) => {
      if (submitting.current || dialog === "success") return;
      if (approval.test(text) && !dialog) {
        if (state.confirmedAt) return "이미 확인한 견적입니다.";
        if (!quote.lines.length || quote.missing.length || verdict.blocked)
          return "살 가구와 배치 검사 결과를 먼저 확인해 주세요.";
        return approve().then((reply) => reply ?? "견적 확인 결과를 확인해 주세요.");
      }
      if (payment.test(text)) {
        if (!eligible || stale) return "현재 구성과 금액으로 견적을 먼저 확인해 주세요.";
        return pay().then((reply) => reply ?? "구매 내역 저장 결과를 확인해 주세요.");
      }
    },
    true,
    [state.quoteId, quote.total, dialog, ...quote.lines.map((line) => line.product.sku)].join("|"),
  );
  const own = ROLES.filter(
    (role) => state.own[role] && state.items.some((item) => item.role === role),
  );
  const bed = quote.lines.some((line) => line.role === "bed");
  const folding = quote.lines.some((line) => unfolds(line.product));
  const { room } = state;
  const priceNotes = new Set(quote.lines.flatMap(({ product }) => product.price_note ?? []));
  const pieces = quote.lines.reduce((sum, line) => sum + line.quantity, 0);
  return (
    <div className="ic-step ic-quote print-area">
      <StepHeading title="견적">
        {companyName} 가구 상담, 방 {cm(room.width)} × {cm(room.depth)}cm
      </StepHeading>

      <div className="ic-total">
        <span>가구 {pieces}개 합계</span>
        <strong data-testid="quote-total">{won(quote.total)}</strong>
        {quote.left === null ? (
          <p>예산을 정하지 않았습니다.</p>
        ) : quote.left >= 0 ? (
          <p>
            예산 {won(state.budget!)}에서 {won(quote.left)} 남습니다.
          </p>
        ) : (
          <p data-over="">
            예산 {won(state.budget!)}보다 {won(-quote.left)} 많습니다.
          </p>
        )}
      </div>

      <ul className="ic-lines">
        {quote.lines.map(({ role, product, quantity }) => (
          <li key={role} data-testid={`quote-line-${role}`}>
            <ProductPhoto product={product} />
            <div>
              <small>{ROLE_LABELS[role]}</small>
              <strong title={product.name}>
                {seriesName(product)} {typeText(product)}
              </strong>
              <span>
                {sizeText({
                  width: product.width_mm ?? 0,
                  depth: product.depth_mm ?? 0,
                  height: product.height_mm ?? 0,
                })}
                , {colorText(product.color)}
              </span>
              <span className="ic-sku">상품 번호 {product.sku}</span>
            </div>
            <div>
              {quantity > 1 && (
                <span className="ic-unit">
                  {won(product.price)} × {quantity}
                </span>
              )}
              <strong>{won(product.price * quantity)}</strong>
              <button
                type="button"
                className="pc-inline-button no-print"
                onClick={() => dispatch({ type: "GO", step: "pick" })}
              >
                바꾸기
              </button>
            </div>
          </li>
        ))}
      </ul>
      {quote.missing.length > 0 && (
        <p className="ic-warning" role="status">
          아직 고르지 않은 가구가 있습니다:{" "}
          {quote.missing.map((role) => ROLE_LABELS[role]).join(", ")}
        </p>
      )}

      <section
        className="ic-verdict"
        data-blocked={verdict.blocked ? "" : undefined}
        aria-labelledby="ic-quote-layout"
      >
        <h2 id="ic-quote-layout">
          {verdict.blocked
            ? `배치에 걸리는 곳 ${verdict.issues.length}군데`
            : "배치에 걸리는 곳이 없습니다"}
        </h2>
        {verdict.blocked ? (
          <>
            <ul>
              {verdict.issues.map((issue) => (
                <li key={issue.key}>{issue.text}</li>
              ))}
            </ul>
            <button
              type="button"
              className="pc-inline-button no-print"
              onClick={() => dispatch({ type: "GO", step: "place" })}
            >
              배치 고치기
            </button>
          </>
        ) : (
          <p>
            {passText(verdict, state.rules)} 적어 주신 방 크기와 상품 크기로 계산한 결과이고,
            콘센트와 걸레받이는 보지 않습니다.
          </p>
        )}
        {own.length > 0 && (
          <p>집에 있는 {own.map((role) => ROLE_LABELS[role]).join(", ")}도 함께 놓아 봤습니다.</p>
        )}
      </section>

      <div className="ic-print-plan">
        <PlanSketch room={room} items={state.items} />
      </div>

      <section className="ic-excluded" aria-labelledby="ic-excluded">
        <h2 id="ic-excluded">금액에 들어 있지 않은 것</h2>
        <ul>
          <li>배송비와 설치비</li>
          {bed && <li>매트리스. 상품 이름에 매트리스 포함이라고 적힌 것만 들어 있습니다.</li>}
          {folding && (
            <li>펼치는 가구는 접은 크기로 놓았습니다. 펼친 크기는 상품 쪽에서 확인해 주세요.</li>
          )}
        </ul>
        {[...priceNotes].map((note) => (
          <p key={note} className="pc-fineprint">
            {note}
          </p>
        ))}
      </section>

      <div className="ic-actions">
        {state.confirmedAt ? (
          <p className="ic-confirmed" role="status" data-testid="quote-confirmed">
            <strong>이 구성으로 확인했습니다.</strong>
            {dateTime.format(new Date(state.confirmedAt))}.{" "}
            {example
              ? "예시 견적은 판매점에는 보내지 않습니다."
              : "모의 결제하면 구매 내역이 저장되고 판매점 재고가 줄어듭니다."}
          </p>
        ) : (
          <p>
            확인을 눌러도 주문이나 결제가 되지 않습니다.
            {example && " 예시 상품이라 저장도 되지 않습니다."}
          </p>
        )}
        <BackStepButton state={state} dispatch={dispatch} />
        <button
          type="button"
          className="pc-button pc-primary no-print"
          disabled={!eligible}
          onClick={() => {
            setStale(false);
            setError("");
            setDialog("pay");
          }}
        >
          결제하기
        </button>
        {state.confirmedAt && !eligible && (
          <p>살 가구를 모두 고르고 배치에 걸리는 곳을 고쳐 주세요.</p>
        )}
        {dialog === "pay" && (
          <Modal
            consultationInput
            title="모의 결제"
            onClose={pending ? undefined : () => setDialog(null)}
          >
            <p>
              가구 {pieces}개 · 합계 <strong>{won(quote.total)}</strong>
            </p>
            <p>
              실제 금액은 청구되지 않습니다.{" "}
              {example
                ? "예시 구매는 이 화면에서만 확인할 수 있습니다."
                : "결제에 동의하면 구매 내역이 마이페이지에 저장되고 판매점 재고가 상품별로 1개씩 줄어듭니다."}
            </p>
            {error && <p role="alert">{error}</p>}
            {stale ? (
              <button
                type="button"
                className="pc-button pc-primary"
                onClick={() => {
                  setDialog(null);
                  onRefresh();
                }}
              >
                상품 다시 고르기
              </button>
            ) : (
              <button
                type="button"
                className="pc-button pc-primary"
                disabled={pending}
                onClick={() => void pay()}
              >
                {pending ? "저장 중…" : "동의하고 결제하기"}
              </button>
            )}
          </Modal>
        )}
        {dialog === "success" && (
          <Modal title="결제가 성공적으로 되었습니다!">
            <p>
              {example
                ? "모의 결제를 완료했습니다."
                : "마이페이지에서 구매 내역을 확인할 수 있습니다."}
            </p>
            <button type="button" className="pc-button pc-primary" onClick={onHome}>
              홈으로 가기
            </button>
          </Modal>
        )}
        {error && !dialog && (
          <p role="alert">
            {error}{" "}
            {stale && (
              <button type="button" onClick={onRefresh}>
                상품 다시 고르기
              </button>
            )}
          </p>
        )}
        {!state.confirmedAt && (
          <button
            type="button"
            className="pc-button pc-primary no-print"
            disabled={pending || quote.missing.length > 0 || verdict.blocked}
            onClick={() => void approve()}
          >
            이 구성으로 확인
          </button>
        )}
      </div>
    </div>
  );
}
