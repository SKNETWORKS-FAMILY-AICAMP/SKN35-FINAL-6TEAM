import { describe, expect, it } from "vitest";
import {
  ECHO_EARLY_MS,
  ECHO_WINDOW_MS,
  isEcho,
  rememberSpoken,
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
