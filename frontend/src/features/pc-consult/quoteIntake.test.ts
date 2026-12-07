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

it.each<[string, ReturnType<typeof quoteIntake>]>([
  ["300만 원 게임용 PC 추천해 줘", { budget: 3_000_000, purposes: ["gaming"] }],
  ["300만 원 PC 추천해 줘", { budget: 3_000_000, purposes: [] }],
  ["컴퓨터 하나 사고 싶은데요", { budget: 0, purposes: [] }],
  ["견적 부탁해요", { budget: 0, purposes: [] }],
  ["배그용으로 250만 원 견적 부탁드려요", { budget: 2_500_000, purposes: ["gaming"] }],
  ["사무용 컴퓨터 100만 원 정도로 맞춰 주세요", { budget: 1_000_000, purposes: ["other"] }],
  ["그래픽카드에 50만 원, 전체 200만 원으로 조립 PC 맞춰 줘", { budget: 2_000_000, purposes: [] }],
  [
    "4K 60프레임 게임용 데스크탑 짜 줘",
    { budget: 0, purposes: ["gaming"], resolution: "4k", frameRate: "60" },
  ],
  ["삼백만 원 게임용 PC 추천해 줘", { budget: 3_000_000, purposes: ["gaming"] }],
  ["100만 원으로 괜찮은 게임용 PC 맞춰 줘", { budget: 1_000_000, purposes: ["gaming"] }],
  ["300만 원으로 게임용 PC 맞춰 줄래?", { budget: 3_000_000, purposes: ["gaming"] }],
  ["가능하면 조용한 게임용 PC로 견적 내 줘", { budget: 0, purposes: ["gaming"] }],
])("새 PC 견적을 부탁하는 말이면 조건 입력을 연다: %s", (text, draft) => {
  expect(quoteIntake(text)).toEqual(draft);
});

it.each([
  "새 PC 견적 내지 마세요.",
  "만약 게임용 PC를 150만 원에 맞춘다면 4K가 가능해요?",
  "150만 원 게임용 노트북 추천해 줘.",
  "PC에 꽂을 그래픽카드만 30만원 안으로 추천해 주세요.",
  "새 PC에 꽂을 메모리만 추천해 주세요.",
  "QHD 144Hz랑 4K 60Hz 차이가 뭐예요?",
  "모니터 추천해 줘",
  "컴퓨터가 느려요",
  "기존 PC 업그레이드 견적 내줘",
  "제 PC 부품 견적 내줘",
  "150만 원이면 AMD랑 인텔 중 어느 PC가 좋을까요?",
  "예산이 200만원이라면 새 PC 견적 짜줘",
  "지금 선택한 PC 케이스 색상 맞춰줘",
  "가구 배송비 견적 부탁해요",
  "300만 원이면 게임용 PC 맞출 수 있어?",
  "300만 원으로 게임용 PC 맞추는 게 좋을까?",
  "게임용 PC 맞추려면 얼마 들어?",
  "게임용 PC 맞추면 뭐가 좋아?",
  "게임용 PC 견적 맞춰줄 필요는 없어",
  "게임용 PC 견적 받을 수 있어?",
])("조립을 요청하지 않으면 기존 상담에 남긴다: %s", (text) => {
  expect(quoteIntake(text)).toBeNull();
});
