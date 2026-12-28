import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { createMicLevelStore } from "./micLevel";
import { VoiceBar } from "./VoiceBar";
import { VoiceBarContext, type VoiceBarModel } from "./voiceBarContext";

const noop = () => undefined;
const model: VoiceBarModel = {
  status: {
    kind: "idle",
    label: "음성 상담 대기",
    detail: "마이크로 말하거나 아래 칸에 적어 주세요",
  },
  heard: "",
  micEnabled: false,
  micDisabled: false,
  reading: false,
  toggleMic: noop,
  stopReading: noop,
  talk: null,
  level: null,
};

function render(change: Partial<VoiceBarModel>, placement: "window" | "dock" = "window") {
  return renderToStaticMarkup(
    createElement(
      VoiceBarContext.Provider,
      { value: { ...model, ...change } },
      createElement(VoiceBar, { placement }),
    ),
  );
}

describe("얇은 음성 줄", () => {
  it("대화 칸 밖에서는 그리지 않는다", () => {
    expect(renderToStaticMarkup(createElement(VoiceBar, { placement: "window" }))).toBe("");
  });

  it("상태와 들은 말을 한 줄로 보이고, 창 안에서만 상태를 알린다", () => {
    const window = render({
      status: { kind: "recognizing", label: "말씀 인식 중", detail: "말씀을 마치면 바로 보내요" },
      heard: "예산은 이백만 원",
      micEnabled: true,
    });
    expect(window).toContain('data-status="recognizing"');
    expect(window).toContain("말씀 인식 중");
    expect(window).toContain("&quot;예산은 이백만 원&quot;");
    expect(window).toContain('role="status"');
    expect(window).toContain("마이크 끄기");
    expect(render({}, "dock")).not.toContain('role="status"');
  });

  it("창 안에서는 창 뒤에 가려진 입력칸 대신 창을 띄운 채로 할 수 있는 일을 적는다", () => {
    expect(render({})).toContain("마이크를 켜면 창을 띄운 채로 말할 수 있어요");
    expect(render({})).not.toContain("아래 칸");
    expect(render({}, "dock")).toContain("마이크로 말하거나 아래 칸에 적어 주세요");
    const talk = { label: "누르고 말하기", pressed: false, disabled: false, run: noop };
    expect(render({ micDisabled: true, talk })).toContain("누르고 말하기를 누르고 말씀하세요");
    // 듣거나 일하는 중에는 음성 칸과 같은 설명을 씁니다.
    const working = render({
      status: {
        kind: "working",
        label: "에이전트 작업 중",
        detail: "업무팀이 받은 작업을 처리하고 있어요",
      },
    });
    expect(working).toContain("업무팀이 받은 작업을 처리하고 있어요");
  });

  it("듣는 중에 소리 크기를 받으면 점에 그 단계를 싣고, 받지 않으면 싣지 않는다", () => {
    const level = createMicLevelStore();
    level.set(3);
    const listening: VoiceBarModel["status"] = {
      kind: "listening",
      label: "듣는 중",
      detail: "말씀을 마치면 바로 보내요",
    };
    const heard = render({ status: listening, micEnabled: true, level });
    expect(heard).toMatch(/class="voice-bar-dot"[^>]*data-level="3"/);
    expect(render({})).not.toContain("data-level");
  });

  it("읽는 동안에는 마이크 대신 그만 읽기를 둔다", () => {
    const markup = render({ reading: true, micEnabled: true });
    expect(markup).toContain("그만 읽기");
    expect(markup).not.toContain("마이크 끄기");
  });

  it("브라우저 인식이 없으면 누르고 말하기만 두고, 둘 다 되면 둘 다 둔다", () => {
    const talk = { label: "누르고 말하기", pressed: false, disabled: false, run: noop };
    const only = render({ micDisabled: true, talk });
    expect(only).toContain("누르고 말하기");
    expect(only).not.toContain("마이크 켜기");
    const both = render({ talk });
    expect(both).toContain("누르고 말하기");
    expect(both).toContain("마이크 켜기");
    // 브라우저 인식도 서버 받아쓰기도 없으면 켤 수 없는 마이크 단추를 막아 둡니다.
    expect(render({ micDisabled: true })).toMatch(/<button[^>]*disabled=""[^>]*>.*마이크 켜기/);
  });
});
