import { expect, it } from "vitest";
import { blankSurvey, consultReducer, initialConsultState, surveyErrors } from "./state";
import {
  needsTowerBudget,
  quoteIntake,
  replacementIntake,
  surveyAnswer,
  surveyFields,
} from "./quoteIntake";

it.each([
  "일단 200만원이면 어떤 구성까지 가능해",
  "예산을 200만으로 올리면",
  "GPU를 65만원으로 바꾸면?",
])("가정은 설문에 적용하지 않는다 %s", (text) => {
  expect(surveyAnswer(text, blankSurvey("new"))).toBeNull();
});

it("주사율을 별도로 언급했을 때 목표 FPS만 사용한다", () => {
  expect(surveyFields("QHD 144Hz 모니터로 144fps 목표").frameRate).toBe("144");
  expect(surveyFields("모니터 144헤르츠, 60프레임 원해").frameRate).toBe("60");
  expect(surveyFields("모니터는 144Hz 게임용이야").frameRate).toBeUndefined();
});

it("모니터 포함 예산은 본체 금액을 확인한 후 적용한다", () => {
  const text = "모니터 포함 150만원으로 게임용 PC 맞춰줘";
  expect(needsTowerBudget(text)).toBe(true);
  const next = surveyAnswer(text, blankSurvey("new"))!;
  expect(next.budget).toBe(0);
  expect(next.purposes).toEqual(["gaming"]);
  expect(surveyAnswer("본체만 120만으로", next)?.budget).toBe(1200000);
  expect(surveyFields("모니터 포함 총 150만 원이고 본체만 120만 원").budget).toBe(1200000);
  expect(surveyFields("본체만 120만 원, 모니터 포함 총 150만 원").budget).toBe(1200000);
});

it("원 생략과 부품별 금액을 구분한다", () => {
  expect(quoteIntake("게임용 본체 150만으로 맞춰줘")?.budget).toBe(1500000);
  expect(surveyFields("GPU 예산 50만").budget).toBe(0);
  expect(surveyFields("그래픽카드만 65만원으로").budget).toBe(0);
  expect(surveyFields("재생 수 150만개").budget).toBe(0);
  expect(surveyFields("전체 예산 150만, GPU 50만").budget).toBe(1500000);
});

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

it("교체 상담에서 음성과 선택창으로 모은 조건은 같은 설문에 남는다", () => {
  const initial = consultReducer(initialConsultState(), {
    type: "CHOOSE_MODE",
    mode: "replacement",
  }).survey!;
  const owned = surveyAnswer("보유 cpu는 i5-12400입니다", initial)!;
  expect(owned.owned.cpu).toMatchObject({ name: "i5-12400", part: null });
  const result = surveyAnswer("게임이 끊겨요. 예산은 80만 원", owned)!;
  expect(surveyErrors(result)).toEqual({});
  expect(result).toMatchObject({
    budget: 800000,
    purposes: ["gaming"],
    problems: ["gaming"],
    owned: owned.owned,
  });
  expect(surveyAnswer("게임용이면 얼마인가요?", result)).toBeNull();
});

it("자연어로 설명한 보유 구성과 렉을 교체 설문에 채운다", () => {
  const message = "RTX 3060이랑 라이젠 5600 쓰는데 게임할 때 렉이 걸려. 예산은 80만원";
  expect(replacementIntake(message)).toBe(true);
  const survey = consultReducer(initialConsultState(), {
    type: "CHOOSE_MODE",
    mode: "replacement",
  }).survey!;
  const filled = surveyAnswer(message, survey)!;
  expect(filled.owned.gpu?.name).toBe("RTX 3060");
  expect(filled.owned.cpu?.name).toBe("라이젠 5600");
  expect(filled.problems).toContain("gaming");
  expect(surveyErrors(filled)).toEqual({});
  expect(replacementIntake("고성능 게임용 컴퓨터 견적 짜줘")).toBe(false);
});

it("PC나 견적을 말하지 않아도 전체 예산과 부품 추천 요청으로 조립을 시작한다", () => {
  expect(
    quoteIntake("나 500만원 선에서 고성능게임을 하고 싶은데 이에 알맞은 부품 추천해줘"),
  ).toEqual({
    budget: 5_000_000,
    purposes: ["gaming"],
  });
  expect(surveyFields("GPU 예산은 200만 원이고 전체 예산은 500만 원이야").budget).toBe(5_000_000);
  expect(surveyFields("GPU에는 200만원까지").budget).toBe(0);
  expect(quoteIntake("고사양 게임용 PC 배송은 언제 돼요?")).toBeNull();
});

it.each([
  ["183만 5천 원", 1_835_000],
  ["183만5천원", 1_835_000],
  ["이백삼만 원", 2_030_000],
  ["칠십육만 이천 원", 762_000],
  ["칠십삼만천원", 731_000],
  ["30만 4500원", 304_500],
  ["35.5만원", 355_000],
  ["32만 75천원", 0],
  ["이삼십만원", 0],
  ["- 183만5천원", 0],
  ["183.5만 5천원", 0],
])("구매 예산 전체를 원으로 읽는다 %s", (money, expected) => {
  expect(surveyFields("전체 예산은 " + money + "입니다.").budget).toBe(expected);
  expect(surveyFields("GPU 예산은 " + money).budget).toBe(0);
});
