import { expect, it } from "vitest";
import { designRevision, spokenGpuBudget } from "./designRevision";

it.each([
  ["나 엄마한테 용돈 받아서 예산이 600만원이 되었어 다시 견적 짜줘", { budget: 6_000_000 }],
  ["전체 예산을 6,000,000원으로 바꿔줘", { budget: 6_000_000 }],
  ["예산을 150만으로 바꿔줘", { budget: 1_500_000 }],
  ["예산 200만원이면 다시 견적 짜줘", null],
  ["모니터 포함 예산을 150만원으로 바꿔줘", null],
  ["난 인텔만 하고싶다고 했잖아", { cpuBrand: "Intel" }],
  ["난 인텔만 쓰고 싶지 않아", null],
  ["그래픽카드는 AMD만 쓰고 싶어", null],
  ["CPU AMD에서 인텔로 바꾸고 싶어", { cpuBrand: "Intel" }],
  ["Intel에서 AMD CPU로 바꿔줘", { cpuBrand: "AMD" }],
  [
    "총예산 600만 원으로 다시 견적 짜줘. CPU는 인텔로 바꿔줘",
    { budget: 6_000_000, cpuBrand: "Intel" },
  ],
  ["600만원이면 어떤가요?", null],
  ["예산이 600만원이라면 다시 짜는 게 좋을까?", null],
  ["CPU 예산을 50만원으로 올려줘", null],
  ["예산을 50만원 더 올려서 다시 견적 짜줘", null],
  ["인텔로 바꾸지 말아줘", null],
  ["인텔로 바꾸면 얼마야?", null],
  ["CPU를 인텔로 바꾸는 방법 알려줘", null],
  ["인텔로 바꿔야 하나요?", null],
  ["GPU를 AMD로 바꿔줘", null],
])("%s", (text, expected) => expect(designRevision(String(text))).toEqual(expected));

it("GPU 금액의 단위를 확인하며 가격 질문과 해상도 변경을 구분한다", () => {
  expect(spokenGpuBudget("gpu에 한 200 써도 돼")).toEqual({ amount: 2_000_000, explicit: false });
  expect(spokenGpuBudget("gpu 예산 200만원")).toEqual({ amount: 2_000_000, explicit: true });
  expect(spokenGpuBudget("gpu에 한 200 쓰면 얼마야?")).toBeNull();
  expect(designRevision("1080p 로 해줘 그럼")).toEqual({ resolution: "fhd" });
});

it("재설계와 그래픽카드 재배정도 복합 금액을 쓴다", () => {
  expect(designRevision("예산을 이백삼만 원으로 변경해 주세요")).toEqual({ budget: 2030000 });
  expect(designRevision("예산을 183만5천원으로 바꿔줘")).toEqual({ budget: 1835000 });
  expect(spokenGpuBudget("GPU 예산 칠십육만 이천 원")).toEqual({ amount: 762000, explicit: true });
  expect(spokenGpuBudget("글카에 76만2천원까지")).toEqual({ amount: 762000, explicit: true });
  expect(spokenGpuBudget("GPU 예산 32만 75천원")).toBeNull();
});
