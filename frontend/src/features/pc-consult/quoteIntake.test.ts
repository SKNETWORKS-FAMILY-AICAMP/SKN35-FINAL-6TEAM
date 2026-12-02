import { expect, it } from "vitest";
import { quoteIntake } from "./quoteIntake";

it.each(["150만 원 안에서 게임용 PC 맞춰줘", "150만원으로 게임용 새 PC 견적 맞춰줘"])(
  "신규 조립 견적 발화에서 예산과 용도를 채운다: %s",
  (text) => {
    expect(quoteIntake(text)).toEqual({ budget: 1_500_000, purposes: ["gaming"] });
  },
);

it("명시한 해상도와 프레임을 담고 미정 예산은 고객이 채운다", () => {
  expect(quoteIntake("QHD 144Hz 게임이랑 영상 편집용 PC 조립해 주세요")).toEqual({
    budget: 0,
    purposes: ["gaming", "video"],
    resolution: "qhd",
    frameRate: "144",
  });
  expect(quoteIntake("그래픽카드 예산 50만원으로 조립 PC 견적 내줘")?.budget).toBe(0);
});

it.each([
  "기존 PC 업그레이드 견적 내줘",
  "제 PC 부품 견적 내줘",
  "150만 원이면 AMD랑 인텔 중 어느 PC가 좋을까요?",
  "예산이 200만원이라면 새 PC 견적 짜줘",
  "지금 선택한 PC 케이스 색상 맞춰줘",
  "가구 배송비 견적 부탁해요",
])("조립을 요청하지 않으면 기존 상담에 남긴다: %s", (text) => {
  expect(quoteIntake(text)).toBeNull();
});
