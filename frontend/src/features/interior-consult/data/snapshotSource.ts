/** 저장소에 담아 둔 예시 상품. 2026-12-03 에 카탈로그에서 종류별로 골라 옮긴 실제 상품 정보다. */
import type { Product } from "../types";
import type { InteriorSource } from "./source";

const PRICE_NOTE =
  "IKEA 영국 가격을 2026-11-30 유럽중앙은행 환율로 바꾼 참고 금액입니다. 국내 판매가와 다릅니다.";

export const snapshotSource: InteriorSource = {
  kind: "example",
  async products(role) {
    const { default: all } = await import("./interiorSnapshot.json");
    return (all as Product[])
      .filter((item) => item.role === role)
      .map((item) => ({ ...item, price_note: PRICE_NOTE }));
  },
  ask: null,
};
