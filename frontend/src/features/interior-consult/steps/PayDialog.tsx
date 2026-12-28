import { Modal, PopupTotal } from "../../pc-consult/components/ui";

/** 모의 결제 팝업. PC 상담의 견적 확정 팝업과 같은 순서로 금액, 안내, 단추를 둔다 */
export function PayDialog({
  pieces,
  total,
  example,
  stale,
  pending,
  error,
  onBack,
  onPay,
  onRefresh,
}: {
  pieces: number;
  total: number;
  example: boolean;
  stale: boolean;
  pending: boolean;
  error: string;
  onBack: () => void;
  onPay: () => void;
  onRefresh: () => void;
}) {
  return (
    <Modal consultationInput title="모의 결제" onClose={pending ? undefined : onBack}>
      <p>가구 {pieces}개를 모의 결제합니다.</p>
      <PopupTotal amount={total} />
      <p className="pc-footnote">
        실제 금액은 청구되지 않습니다.{" "}
        {example
          ? "예시 구매는 이 화면에서만 확인할 수 있습니다."
          : "결제에 동의하면 구매 내역이 마이페이지에 저장되고 판매점 재고가 상품별로 1개씩 줄어듭니다."}
      </p>
      {error && <p role="alert">{error}</p>}
      <div className="pc-actions">
        <button
          type="button"
          className="pc-button pc-secondary"
          disabled={pending}
          onClick={onBack}
        >
          돌아가기
        </button>
        {stale ? (
          <button type="button" className="pc-button pc-primary" onClick={onRefresh}>
            상품 다시 고르기
          </button>
        ) : (
          <button type="button" className="pc-button pc-primary" disabled={pending} onClick={onPay}>
            {pending ? "저장 중…" : "동의하고 결제하기"}
          </button>
        )}
      </div>
    </Modal>
  );
}

export function PaySuccessDialog({ example, onHome }: { example: boolean; onHome: () => void }) {
  return (
    <Modal title="결제가 성공적으로 되었습니다!">
      <p>
        {example ? "모의 결제를 완료했습니다." : "마이페이지에서 구매 내역을 확인할 수 있습니다."}
      </p>
      <div className="pc-actions">
        <button type="button" className="pc-button pc-primary" onClick={onHome}>
          홈으로 가기
        </button>
      </div>
    </Modal>
  );
}
