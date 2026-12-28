import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { PopupTotal } from "../../pc-consult/components/ui";
import { PayDialog, PaySuccessDialog } from "./PayDialog";

const props = {
  pieces: 3,
  total: 1_234_500,
  example: false,
  stale: false,
  pending: false,
  error: "",
  onBack() {},
  onPay() {},
  onRefresh() {},
};
const pay = (change: Partial<typeof props> = {}) =>
  renderToStaticMarkup(createElement(PayDialog, { ...props, ...change }));

describe("가구 모의 결제 팝업", () => {
  it("금액을 원으로 크게 보이고 ₩ 기호는 쓰지 않는다", () => {
    const html = pay();
    expect(html).toContain('<strong class="pc-confirm-total">1,234,500원</strong>');
    expect(html).not.toContain("₩");
  });

  it("돌아가기와 결제 단추를 오른쪽 단추 줄에 이 순서로 둔다", () => {
    expect(pay()).toMatch(
      /<div class="pc-actions"><button[^>]*pc-secondary[^>]*>돌아가기<\/button><button[^>]*pc-primary[^>]*>동의하고 결제하기<\/button><\/div>/,
    );
  });

  it("상품이 바뀌어 결제할 수 없으면 다시 고르기로 바꾸고 돌아가기는 남긴다", () => {
    const html = pay({ stale: true });
    expect(html).toContain("상품 다시 고르기");
    expect(html).not.toContain("동의하고 결제하기");
    expect(html).toContain("돌아가기");
  });

  it("저장하는 동안에는 돌아가기와 결제 단추가 잠기고 닫기 단추가 없다", () => {
    const html = pay({ pending: true });
    expect(html).toMatch(/<button[^>]*disabled[^>]*>돌아가기<\/button>/);
    expect(html).toMatch(/<button[^>]*disabled[^>]*>저장 중…<\/button>/);
    expect(html).not.toContain("창 닫기");
  });

  it("평소에는 닫기 단추가 있고 오류는 알림으로 보인다", () => {
    const html = pay({ error: "구매 내역을 저장하지 못했습니다." });
    expect(html).toContain("창 닫기");
    expect(html).toContain('role="alert"');
  });

  it("예시 상담이면 예시라는 안내를 쓴다", () => {
    expect(pay({ example: true })).toContain("예시 구매는 이 화면에서만 확인할 수 있습니다.");
    expect(pay()).toContain("마이페이지에 저장");
  });
});

describe("결제 완료 팝업", () => {
  it("홈으로 가기 단추도 같은 단추 줄 안에 둔다", () => {
    const html = renderToStaticMarkup(
      createElement(PaySuccessDialog, { example: false, onHome() {} }),
    );
    expect(html).toMatch(/<div class="pc-actions"><button[^>]*>홈으로 가기<\/button><\/div>/);
  });
});

describe("팝업 금액", () => {
  it("값이 없으면 가격 미등록으로 보인다", () => {
    expect(renderToStaticMarkup(createElement(PopupTotal, { amount: Number.NaN }))).toContain(
      "가격 미등록",
    );
  });

  it("소수는 반올림해 원 단위로 보인다", () => {
    expect(renderToStaticMarkup(createElement(PopupTotal, { amount: 99_999.6 }))).toContain(
      "100,000원",
    );
  });
});
