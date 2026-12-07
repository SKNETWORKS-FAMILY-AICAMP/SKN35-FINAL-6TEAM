import { describe, expect, it } from "vitest";
import {
  applyConditions,
  koreanNumber,
  readConditions,
  surveySpeech,
  type Conditions,
} from "./surveySpeech";
import type { Survey } from "./types";

const survey: Survey = {
  mode: "new",
  budget: 1_500_000,
  purposes: ["gaming"],
  resolution: "fhd",
  frameRate: "60",
  workScale: "basic",
  problems: [],
  problemNote: "",
  owned: {},
};

it.each([
  ["300만", 3_000_000],
  ["2백50만", 2_500_000],
  ["이백오십만", 2_500_000],
  ["삼백 만", 3_000_000],
  ["천만", 10_000_000],
  ["1억 2천만", 120_000_000],
  ["1.5억", 150_000_000],
  ["1,500,000", 1_500_000],
  ["백사십사", 144],
])("수를 읽는다: %s", (text, value) => expect(koreanNumber(text)).toBe(value));

describe("설문을 보는 중에 한 말", () => {
  it.each<[string, Partial<Survey>]>([
    ["예산 200으로", { budget: 2_000_000 }],
    ["예산은 300만 원이요", { budget: 3_000_000 }],
    ["300", { budget: 3_000_000 }],
    ["120으로 해 주세요", { budget: 1_200_000 }],
    ["200만 원으로 하면 될 것 같아요", { budget: 2_000_000 }],
    ["한 이백 정도요", { budget: 2_000_000 }],
    ["이백오십이요", { budget: 2_500_000 }],
    ["삼백만 원으로 바꿔 줘", { budget: 3_000_000 }],
    ["이백 오십만 원 정도 생각하고 있어요", { budget: 2_500_000 }],
    ["예산은 1,800,000원이에요", { budget: 1_800_000 }],
    ["50만 원 더 올려 줘", { budget: 2_000_000 }],
    ["예산 20만 원 줄여 줘", { budget: 1_300_000 }],
    ["300까지 올려 줘", { budget: 3_000_000 }],
    ["200에서 250만 원 사이로 해 주세요", { budget: 2_500_000 }],
    ["200만 원 안에서 맞춰 주세요", { budget: 2_000_000 }],
    ["QHD 144로 해 줘", { resolution: "qhd", frameRate: "144" }],
    ["큐에이치디에 백사십사 프레임이요", { resolution: "qhd", frameRate: "144" }],
    ["해상도는 4K로 바꿔 주세요", { resolution: "4k" }],
    ["4K 60프레임이면 좋겠어요", { resolution: "4k", frameRate: "60" }],
    ["프레임은 144로요", { frameRate: "144" }],
    ["영상 편집도 해요", { purposes: ["gaming", "video"] }],
    ["포토샵이랑 프리미어도 써요", { purposes: ["gaming", "video", "image"] }],
    ["게임 말고 사진 보정이요", { purposes: ["image"] }],
    ["사무용으로 바꿔 줘", { purposes: ["other"] }],
    ["용도는 영상 편집이에요", { purposes: ["video"] }],
    ["게임은 빼 줘", { purposes: [] }],
    ["큰 파일 작업을 많이 해요", { workScale: "large" }],
    [
      "배그 할 거라서 QHD에 144, 예산은 250만 원이요",
      { budget: 2_500_000, resolution: "qhd", frameRate: "144" },
    ],
  ])("값을 바꾼다: %s", (text, patch) => {
    const request = surveySpeech(text);
    expect(request).toMatchObject({ go: null, plain: true });
    expect(applyConditions(survey, request!.found)).toEqual({ ...survey, ...patch });
  });

  it("설문에 없는 프레임은 가까운 값으로 적고 말한 값을 남긴다", () => {
    expect(surveySpeech("165헤르츠 모니터예요")?.found).toEqual({
      frameRate: "144",
      heardFrames: 165,
    });
  });

  it.each([
    "이대로 시작해 줘",
    "시작",
    "시작할게요",
    "상담 시작해 주세요",
    "네 그대로 진행해 주세요",
    "견적 내 줘",
    "좋아 이대로 가자",
    "이제 부품 골라 줘",
    "기본값으로 두고 시작해 주세요",
  ])("바로 시작한다: %s", (text) =>
    expect(surveySpeech(text)).toEqual({ found: {}, go: "start", answer: null, plain: true }),
  );

  it("값과 시작을 한 문장에 말해도 읽는다", () => {
    expect(surveySpeech("예산 250만 원으로 하고 시작해 줘")).toEqual({
      found: { budget: { amount: 2_500_000 } },
      go: "start",
      answer: null,
      plain: true,
    });
  });

  it.each([
    "다음",
    "다음 단계로 가 주세요",
    "확인",
    "다 적었어요",
    "기본값으로 할게요",
    "그게 다예요",
  ])("확인 화면으로 넘긴다: %s", (text) => expect(surveySpeech(text)?.go).toBe("review"));
  it.each(["고칠래요", "조건 좀 바꿀게요", "수정할 게 있어요", "설문으로 돌아가 줘", "뒤로 가 줘"])(
    "다시 고친다: %s",
    (text) => expect(surveySpeech(text)?.go).toBe("edit"),
  );
  it.each(["네", "응 좋아", "네, 맞아요.", "그렇게 해 주세요"])("대답으로 읽는다: %s", (text) =>
    expect(surveySpeech(text)?.answer).toBe("yes"),
  );
  it.each(["아니요", "아니 별로"])("거절로 읽는다: %s", (text) =>
    expect(surveySpeech(text)?.answer).toBe("no"),
  );

  it.each([
    "예산 200만 원이면 충분해?",
    "QHD랑 4K 차이가 뭐예요?",
    "144프레임 나오려면 얼마 필요해요?",
    "게임하면 발열이 심한가요?",
    "이거 언제 배송돼요?",
    "모니터도 포함인가요?",
    "시작하기 전에 하나만 물어볼게요",
    "만약 300만 원으로 올리면 뭐가 달라져?",
    "천만에요",
    "이만 할게요",
    "영상 편집도 잘 되나요?",
    "그건 나중에 정할게요",
    "백업은 어떻게 해요?",
    "4070으로 해 주세요",
    "32기가로 해 주세요",
  ])("묻는 말과 다른 이야기는 상담으로 보낸다: %s", (text) =>
    expect(surveySpeech(text)).toBeNull(),
  );

  it.each<[string, Conditions]>([
    ["예산은 200만 원이고 조용했으면 좋겠어요", { budget: { amount: 2_000_000 } }],
    ["게임도 하고 방송도 할 거예요", { purposes: { add: ["gaming"], drop: [], only: false } }],
    ["그래픽카드에 80만 원 쓰고 QHD로 할래요", { resolution: "qhd" }],
  ])("다른 내용이 섞이면 읽은 값만 적고 상담에도 보낸다: %s", (text, found) => {
    expect(surveySpeech(text)).toEqual({ found, go: null, answer: null, plain: false });
  });
});

it("첫 화면에서는 단위 없이 말한 수를 예산으로 읽지 않는다", () => {
  expect(readConditions("컴퓨터 2대 맞춰 줘").found).toEqual({});
  expect(readConditions("300으로 맞춰 줘").found).toEqual({});
  expect(readConditions("QHD 144로 맞춰 줘").found).toEqual({
    resolution: "qhd",
    frameRate: "144",
  });
});
