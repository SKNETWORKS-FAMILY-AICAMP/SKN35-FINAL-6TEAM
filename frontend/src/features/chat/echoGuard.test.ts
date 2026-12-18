import { describe, expect, it } from "vitest";
import {
  ECHO_EARLY_MS,
  ECHO_WINDOW_MS,
  dropCompactPrefix,
  growOverheard,
  isEcho,
  rememberSpoken,
  splitOverheard,
  trimOverheard,
  type SpokenLine,
} from "./echoGuard";

const ACK: SpokenLine = { texts: ["네, 잠시만요."], at: 1000, fixed: true };
const QUEUED: SpokenLine = { texts: ["네, 이어서 볼게요."], at: 1000, fixed: true };
const ANSWER: SpokenLine = {
  texts: [
    "RTX 5070 Ti는 지금 129만 원이에요.",
    "알티엑스 오공칠공 티아이는 지금 백이십구만 원이에요.",
  ],
  at: 5000,
};
const QUESTION: SpokenLine = {
  texts: ["CPU와 그래픽카드 가운데 어느 쪽을 먼저 볼까요?"],
  at: 5000,
};
/** 상품 이름 확인 질문(백엔드 voice/check.py 의 꼴). */
const CONFIRM: SpokenLine = {
  texts: ["RTX 5070 Ti 말씀이신가요?", "알티엑스 오공칠공 티아이 말씀이신가요?"],
  at: 5000,
};
/** 읽기용 다듬기는 답을 첫 질문까지 자르므로, 마지막으로 읽은 문장이 짧은 보기 질문인 경우가 많습니다. */
const CHOICES: SpokenLine[] = [
  "게임용인가요, 사무용인가요?",
  "새 제품인가요, 중고인가요?",
  "램은 8기가요, 16기가요?",
  "용도는 어느 쪽인가요, 게임 아니면 사무용?",
].map((text) => ({ texts: [text], at: 5000 }));

describe("스피커 소리 거르기", () => {
  it("방금 읽은 문장의 대부분이 들리면 스피커 소리로 본다", () => {
    expect(isEcho("네 잠시만요", [ACK], 1500)).toBe(true);
    expect(isEcho("오공칠공 티아이는 지금 백이십구만 원이에요", [ANSWER], 6000)).toBe(true);
    expect(isEcho("Ti는 지금 129만 원이에요", [ANSWER], 6000)).toBe(true);
  });

  it("문장 첫머리부터 같은 말은 고객 말로 둔다(첫머리는 받아쓰기를 쉬는 동안 읽힘)", () => {
    // 확인 질문에 모델 이름으로 답한 말
    expect(isEcho("RTX 5070 Ti", [CONFIRM], 5300)).toBe(false);
    expect(isEcho("알티엑스 오공칠공 티아이", [CONFIRM], 5300)).toBe(false);
    expect(isEcho("RTX 5070 Ti요", [CONFIRM], 5300)).toBe(false);
    // 답 문장 전체를 따라 말한 경우도 고객 말로 둡니다(반이중이라 스피커 소리로는 생기지 않음).
    expect(isEcho("RTX 5070 Ti는 지금 129만 원이에요", [ANSWER], 6000)).toBe(false);
    // 확인 질문의 끝 조각은 그대로 거릅니다.
    expect(isEcho("이신가요", [CONFIRM], 5200)).toBe(true);
    // 정해 둔 말은 첫머리부터여도 거릅니다.
    expect(isEcho("네 잠시만요", [ACK], 1200)).toBe(true);
  });

  it("즉시 반응처럼 정해 둔 말은 조각만 들려도 스피커 소리로 본다", () => {
    expect(isEcho("잠시만", [ACK], 1200)).toBe(true);
    expect(isEcho("네 잠", [ACK], 1200)).toBe(true);
    expect(isEcho("볼게요", [QUEUED], 1200)).toBe(true);
  });

  it("답 문장은 끝 조각이 낱말 중간에서 시작하거나 두 낱말에 걸치면 스피커 소리로 본다", () => {
    expect(isEcho("이에요", [ANSWER], 5200)).toBe(true);
    expect(isEcho("먼저 볼까요", [QUESTION], 5200)).toBe(true);
    expect(isEcho("인가요", [CHOICES[1]], 5200)).toBe(true);
    expect(isEcho("아니면 사무용", [CHOICES[3]], 5200)).toBe(true);
  });

  it("받아쓰기가 조금 틀려도 대부분 겹치면 스피커 소리로 본다", () => {
    expect(isEcho("오공칠공 티아이는 지금 백이십구만 원이예요", [ANSWER], 6000)).toBe(true);
  });

  it("질문의 보기를 그대로 답하거나 값을 되묻는 말은 고객 말로 둔다", () => {
    expect(isEcho("그래픽카드", [QUESTION], 5500)).toBe(false);
    expect(isEcho("CPU", [QUESTION], 5500)).toBe(false);
    expect(isEcho("129만 원이요", [ANSWER], 5500)).toBe(false);
    expect(isEcho("5070 Ti로 할게요", [ANSWER], 5500)).toBe(false);
    expect(isEcho("129만 원이에요", [ANSWER], 5500)).toBe(false);
  });

  it("짧은 보기 질문에 보기 하나로 답한 말은 읽기 직후라도 고객 말로 둔다", () => {
    expect(isEcho("사무용", [CHOICES[0]], 5800)).toBe(false);
    expect(isEcho("중고", [CHOICES[1]], 5800)).toBe(false);
    expect(isEcho("16기가", [CHOICES[2]], 5800)).toBe(false);
    expect(isEcho("16기가요", [CHOICES[2]], 5800)).toBe(false);
    // 보기가 문장 끝에 있어도 마지막 낱말 하나를 통째로 말한 것은 답일 수 있습니다.
    expect(isEcho("사무용", [CHOICES[3]], 5800)).toBe(false);
  });

  it("한 글자 답은 거르지 않는다", () => {
    expect(isEcho("네", [ACK], 1100)).toBe(false);
  });

  it("다른 말이거나 시간이 지났으면 거르지 않는다", () => {
    expect(isEcho("그럼 5080은 얼마예요", [ANSWER], 6000)).toBe(false);
    expect(isEcho("네 잠시만요", [ACK], 1000 + ECHO_WINDOW_MS + 1)).toBe(false);
    expect(isEcho("네 잠시만요", [], 1100)).toBe(false);
  });

  it("들은 말의 시작이 읽기를 끝낸 시각보다 앞서면 견주지 않는다(그 전부터 남은 소리의 시각)", () => {
    expect(isEcho("네 잠시만요", [ACK], 1000 - ECHO_EARLY_MS)).toBe(true);
    expect(isEcho("네 잠시만요", [ACK], 1000 - ECHO_EARLY_MS - 1)).toBe(false);
    expect(isEcho("먼저 볼까요", [QUESTION], 5000 - 60_000)).toBe(false);
  });

  it("최근 문장만 기억한다", () => {
    let lines: SpokenLine[] = [];
    for (let index = 0; index < 6; index += 1)
      lines = rememberSpoken(lines, { texts: [`문장 ${index}`], at: index });
    expect(lines.map((line) => line.texts[0])).toEqual(["문장 2", "문장 3", "문장 4", "문장 5"]);
  });
});

describe("끼어들기 B: 읽는 동안 들은 글 나누기", () => {
  const LINES = [
    "그래픽카드는 RTX 5070 을 추천해 드려요.",
    "그래픽카드는 알티엑스 오공칠공을 추천해 드려요.",
  ];

  it("앞쪽 스피커 소리를 걷어 내고 그 뒤 고객 말을 남긴다", () => {
    expect(splitOverheard("추천해 드려요 잠깐만요", LINES)).toEqual({
      echo: "추천해 드려요",
      customer: "잠깐만요",
    });
    // 받아쓰기가 조금 틀린 스피커 소리(추천해요)도 걷어 냅니다.
    expect(splitOverheard("추천해요 아니요 그거 말고요", LINES).customer).toBe(
      "아니요 그거 말고요",
    );
  });

  it("읽는 글에 없는 말로 시작하면 전부 고객 말이고, 한 글자 답은 걷지 않는다", () => {
    expect(splitOverheard("예산 바꿀게요", LINES)).toEqual({ echo: "", customer: "예산 바꿀게요" });
    expect(splitOverheard("네", ["네, 잠시만요."])).toEqual({ echo: "", customer: "네" });
  });

  it("전부 스피커 소리면 고객 말이 없다", () => {
    expect(splitOverheard("그래픽카드는 알티엑스", LINES).customer).toBe("");
  });

  it("띄어쓰기와 부호를 빼고 앞부분을 걷어 낸다", () => {
    expect(dropCompactPrefix("추천해 드려요. 잠깐만요", "추천해드려요")).toBe("잠깐만요");
    expect(dropCompactPrefix("추천해", "추천해드려요")).toBe("");
    expect(dropCompactPrefix("잠깐만요", "추천해드려요")).toBeNull();
    expect(dropCompactPrefix("그대로", "")).toBe("그대로");
  });

  it("한 글자 낱말은 앞뒤 낱말과 붙은 꼴이 읽은 글에 있으면 스피커 소리로 본다", () => {
    const ack = [["네, 잠시만요."]];
    expect(splitOverheard("네 잠시만요", ack)).toEqual({ echo: "네 잠시만요", customer: "" });
    expect(splitOverheard("네 잠시만요 그거 말고 게이밍용으로", ack).customer).toBe(
      "그거 말고 게이밍용으로",
    );
    const answer = [["견적은 오른쪽에서 볼 수 있어요."]];
    expect(splitOverheard("견적은 오른쪽에서 볼 수 있어요", answer).customer).toBe("");
    // 읽기 뒤에 고객이 답한 '네'는 남깁니다.
    expect(splitOverheard("볼 수 있어요 네 그걸로 할게요", answer).customer).toBe(
      "네 그걸로 할게요",
    );
  });

  it("문장 사이의 한 글자 낱말은 바로 다음에 읽은 문장의 첫머리일 때만 걷는다", () => {
    const read = [["견적은 오른쪽에서 볼 수 있어요."], ["네, 다음은 메모리예요."]];
    expect(splitOverheard("볼 수 있어요 네 다음은", read).customer).toBe("");
    // 앞서 읽은 즉시 반응이 '네'로 시작해도, 그 문장이 바로 다음이 아니면 고객 말로 둡니다.
    const earlier = [["네, 잠시만요."], ["견적은 오른쪽에서 볼 수 있어요."]];
    expect(splitOverheard("볼 수 있어요 네 그걸로", earlier).customer).toBe("네 그걸로");
  });

  it("엿듣는 동안 읽은 문장을 모두 견준다(다섯 문장을 넘겨도)", () => {
    const read = [
      ["네, 잠시만요."],
      ["첫째 문장입니다."],
      ["둘째 문장입니다."],
      ["셋째 문장입니다."],
      ["넷째 문장입니다."],
      ["다섯째 문장입니다."],
      ["여섯째 문장입니다."],
    ];
    expect(splitOverheard("첫째 문장입니다 여섯째 문장입니다 그거 말고요", read)).toEqual({
      echo: "첫째 문장입니다 여섯째 문장입니다",
      customer: "그거 말고요",
    });
  });

  it("넘겨받은 뒤 늦게 받아쓰인 스피커 소리도 결과마다 다시 재서 걷어 낸다", () => {
    const lines = [["견적은 오른쪽 화면에서 확인하실 수 있어요."]];
    // 멈출 때는 앞부분만 받아쓰여 있었습니다.
    const echo = { compact: "견적은오른쪽", lines };
    const grown = growOverheard(echo, "견적은 오른쪽 화면에서 확인하실", "그거 말고요");
    expect(grown.compact).toBe("견적은오른쪽화면에서확인하실");
    expect(trimOverheard("견적은 오른쪽 화면에서 확인하실", "그거 말고요", grown)).toEqual({
      finalText: "",
      interimText: "그거 말고요",
    });
    // 앞부분은 줄지 않습니다(받아쓰기가 앞을 고쳐 써서 덜 맞아도 정한 데까지는 걷습니다).
    expect(growOverheard(grown, "견적은", "").compact).toBe("견적은오른쪽화면에서확인하실");
  });

  it("넘겨받은 받아쓰기는 결과가 쌓여도 정한 앞부분만 걷어 낸다", () => {
    const echo = { compact: "추천해드려요", lines: LINES };
    // 끼어들 때는 잠정 글에 스피커 소리와 고객 말이 섞여 있었습니다.
    expect(trimOverheard("", "추천해 드려요 잠깐", echo)).toEqual({
      finalText: "",
      interimText: "잠깐",
    });
    // 나중에 확정되면 확정 글 앞에서 걷어 냅니다.
    expect(trimOverheard("추천해 드려요 잠깐만요", "", echo)).toEqual({
      finalText: "잠깐만요",
      interimText: "",
    });
    // 스피커 소리 일부만 확정됐으면 나머지는 잠정 글 앞에서 걷어 냅니다.
    expect(trimOverheard("추천해", "드려요 잠깐만", echo)).toEqual({
      finalText: "",
      interimText: "잠깐만",
    });
    // 받아쓰기가 앞을 고쳐 쓰면 낱말 단위로 견줍니다.
    expect(trimOverheard("추천해요 잠깐만요", "", echo).finalText).toBe("잠깐만요");
  });
});
