import { describe, expect, it } from "vitest";
import {
  MORE_BEFORE_QUESTION,
  MORE_ON_SCREEN,
  SPOKEN_LIMIT,
  cleanForSpeech,
  shapeForSpeech,
} from "./speechShaping";

// 2026-11-30 실서버 상담 답에서 가져온 꼴(되묻기·목록·근거 표시)을 그대로 둔 예시입니다.
const CLARIFICATION =
  "질문이 약간 모호합니다. ‘RTX 5070’과 ‘RX 9070 XT’가 실제 보유 모델이 맞나요, 아니면 타이핑 실수(예: RTX 4070 vs RX 7900 XT)를 의미하나요? 또한 주로 어떤 해상도/게임을 하시고(1080p/1440p/4K), 레이 트레이싱 성능이나 전력/발열 중 무엇을 더 중요하게 생각하시는지도 알려주세요.";
const LIST =
  "게임용 그래픽카드를 고를 때 주로 확인할 항목들입니다. 간단히 우선순위별로 정리하면:\n\n- 목표 해상도와 목표 프레임(예: 1080p 144Hz, 1440p 60–144Hz)\n- VRAM(메모리) 용량 — 고해상도/텍스처 품질에 영향\n- 메인보드 슬롯 호환성(물리적 길이·PCIe 레인 동작) [근거: BW20261119:CHK-HW19-001]\n- 파워 용량과 보조전원 단자 수 [근거: JINBONG:CHK-MS-002]\n- 케이스 안쪽 길이와 그래픽카드 길이\n- 드라이버와 쓰려는 프로그램 지원 여부\n- 소음과 발열, 쿨러 크기";
const FACTS =
  "RX 9070 XT(문서 근거): 공식 사양상 최소 750W PSU와 8핀 보조전원 2개, PCIe 5.0 x16 요구가 있습니다(전력·전원 여유 필요). 지금 합계는 1,487,000원이에요.";

describe("cleanForSpeech", () => {
  it("빼는 것은 근거 표시와 예시 괄호, 보충 괄호뿐이다", () => {
    expect(cleanForSpeech("파워는 850W 예요 [근거: A:B-1].")).toBe("파워는 850W 예요.");
    expect(cleanForSpeech("해상도(예: 1080p/4K)를 알려 주세요.")).toBe("해상도를 알려 주세요.");
    expect(cleanForSpeech("운영체제(OS) 포함 여부요.")).toBe("운영체제 포함 여부요.");
    expect(cleanForSpeech("배송지(도시/국가)를 알려 주세요.")).toBe("배송지를 알려 주세요.");
  });

  it("숫자가 든 괄호는 내용을 읽고 빗금은 쉼표로 바꾼다", () => {
    expect(cleanForSpeech("RTX 5070(12GB) 이에요.")).toBe("RTX 5070 12GB 이에요.");
    expect(cleanForSpeech("1080/1440/4K 중 무엇인가요?")).toBe("1080, 1440, 4K 중 무엇인가요?");
    // 단위 속 빗금은 남깁니다.
    expect(cleanForSpeech("읽기 속도는 7,000MB/s 정도예요.")).toBe(
      "읽기 속도는 7,000MB/s 정도예요.",
    );
    expect(cleanForSpeech("1080p/1440p 중 어느 쪽인가요?")).toBe("1080p, 1440p 중 어느 쪽인가요?");
    expect(cleanForSpeech("최고/중간 설정")).toBe("최고, 중간 설정.");
    expect(cleanForSpeech("12/03 에 도착해요.")).toBe("12/03 에 도착해요.");
  });

  it("목록 줄은 문장으로 잇고 물음표 뒤에 마침표를 붙이지 않는다", () => {
    expect(cleanForSpeech("확인할 것:\n- 해상도\n- 예산")).toBe("확인할 것. 해상도. 예산.");
    expect(cleanForSpeech("무엇이 필요하신가요? (예: 예산)")).toBe("무엇이 필요하신가요?");
  });
});

describe("shapeForSpeech", () => {
  it("되묻기가 여러 개면 첫 질문까지만 읽고 나머지는 화면에 있다고 질문 앞에 말한다", () => {
    const shaped = shapeForSpeech(CLARIFICATION);
    expect(shaped.truncated).toBe(true);
    expect(shaped.text).toBe(
      `질문이 약간 모호합니다. ${MORE_BEFORE_QUESTION} RTX 5070과 RX 9070 XT가 실제 보유 모델이 맞나요, 아니면 타이핑 실수를 의미하나요?`,
    );
  });

  it("긴 목록 답은 상한 안의 앞부분만 읽고 끝에 화면 안내를 붙인다", () => {
    const shaped = shapeForSpeech(LIST);
    expect(shaped.truncated).toBe(true);
    expect(shaped.text.endsWith(MORE_ON_SCREEN)).toBe(true);
    expect(shaped.text.length).toBeLessThanOrEqual(SPOKEN_LIMIT + MORE_ON_SCREEN.length + 1);
    expect(shaped.text).not.toMatch(/\[|\(|\/|—|^- /u);
  });

  it("숫자·모델명·가격은 바꾸지 않는다", () => {
    const shaped = shapeForSpeech(FACTS);
    for (const value of ["RX 9070 XT", "750W", "8핀", "2개", "PCIe 5.0 x16", "1,487,000원"]) {
      expect(shaped.text).toContain(value);
    }
  });

  it("짧은 답은 자르지 않는다", () => {
    expect(shapeForSpeech("네, 확인했어요. 그 조합이면 맞아요.")).toEqual({
      text: "네, 확인했어요. 그 조합이면 맞아요.",
      truncated: false,
    });
  });

  it("상한보다 긴 첫 문장도 버리지 않는다", () => {
    const long = `${"그래픽카드와 파워와 케이스 크기를 함께 확인해야 합니다 ".repeat(8).trim()}.`;
    const shaped = shapeForSpeech(long);
    expect(shaped.text).toBe(long);
    expect(shaped.truncated).toBe(false);
  });
});

describe("검토에서 나온 경우", () => {
  it("모델 접미어와 조건 괄호는 남기고, 한글 뒤 약자 괄호만 뺀다", () => {
    expect(cleanForSpeech("RTX 5070 (Ti) 모델이에요.")).toBe("RTX 5070 Ti 모델이에요.");
    expect(cleanForSpeech("RTX 5080(품절)과 비교해요.")).toBe("RTX 5080 품절과 비교해요.");
    expect(cleanForSpeech("케이스 89,000원(별도)이에요.")).toBe("케이스 89,000원 별도이에요.");
    expect(cleanForSpeech("운영체제(OS)는 빼요.")).toBe("운영체제는 빼요.");
  });

  it("연월일 날짜는 빗금을 남긴다", () => {
    expect(cleanForSpeech("2026/11/30 에 도착해요.")).toBe("2026/11/30 에 도착해요.");
  });

  it("길어서 잘린 뒤쪽에 질문이 있으면 그 질문은 읽는다", () => {
    const long =
      "CPU는 라이젠 5 9600X, 그래픽카드는 RTX 5070, 메모리는 DDR5 32GB 로 골랐어요. 파워는 750W 골드 등급이고 케이스는 미들 타워예요. 저장장치는 NVMe 1TB 하나예요. 예산은 어느 정도로 생각하세요?";
    const shaped = shapeForSpeech(long);
    expect(shaped.truncated).toBe(true);
    expect(shaped.text.endsWith("예산은 어느 정도로 생각하세요?")).toBe(true);
    expect(shaped.text).toContain(MORE_BEFORE_QUESTION);
  });
});
