import { describe, expect, it } from "vitest";
import { VOICE_STATUS_LABEL, voiceStatus, type VoiceStatusInput } from "./voiceStatus";

const base: VoiceStatusInput = {
  phase: "idle",
  speakingKind: null,
  audible: false,
  micEnabled: false,
  preparing: false,
  recording: false,
  converting: false,
  heard: false,
  understanding: false,
  confirming: false,
  team: null,
  runStatus: undefined,
  answered: false,
  interruption: null,
  retry: null,
  error: null,
  errorKind: null,
  notice: null,
  chatError: null,
  chatLimited: false,
  bargeIn: false,
};

const kind = (patch: Partial<VoiceStatusInput>) => voiceStatus({ ...base, ...patch }).kind;
const listeningMic = { micEnabled: true, phase: "listening" } as const;

describe("음성 상태", () => {
  it("열세 가지 상태를 실제 신호에서만 정한다", () => {
    expect(kind({})).toBe("idle");
    expect(kind({ ...listeningMic, preparing: true })).toBe("preparing");
    expect(kind(listeningMic)).toBe("listening");
    expect(kind({ micEnabled: true, phase: "transcribing", heard: true })).toBe("recognizing");
    expect(kind({ phase: "sending", understanding: true })).toBe("understanding");
    expect(kind({ phase: "sending", runStatus: "running" })).toBe("working");
    expect(kind({ phase: "sending" })).toBe("answering");
    expect(kind({ phase: "speaking", speakingKind: "content", audible: true })).toBe("speaking");
    expect(kind({ answered: true })).toBe("awaiting");
    expect(kind({ ...listeningMic, interruption: "barge_in" })).toBe("barge_in");
    expect(kind({ ...listeningMic, interruption: "stopped" })).toBe("stopped");
    expect(kind({ ...listeningMic, retry: { attempt: 2, max: 3 } })).toBe("retrying");
    expect(kind({ phase: "error", error: "한 번에 500자까지", errorKind: "limit" })).toBe(
      "limited",
    );
    expect(
      kind({ phase: "error", error: "마이크를 찾지 못했습니다.", errorKind: "connection" }),
    ).toBe("error");
    // 시작 전 상태 하나와 열세 가지
    expect(Object.keys(VOICE_STATUS_LABEL)).toHaveLength(14);
    expect(new Set(Object.values(VOICE_STATUS_LABEL)).size).toBe(14);
  });

  it("답 소리가 나기 전에는 말하는 중이라고 하지 않는다", () => {
    expect(
      voiceStatus({ ...base, phase: "speaking", speakingKind: "content", audible: false }),
    ).toMatchObject({ kind: "answering", label: "답변 준비 중" });
    // 즉시 반응("네, 잠시만요")을 읽는 동안에도 답은 아직 오지 않았습니다.
    expect(kind({ phase: "speaking", speakingKind: "ack", audible: true })).toBe("answering");
    expect(kind({ phase: "speaking", speakingKind: "ack", understanding: true })).toBe(
      "understanding",
    );
  });

  it("일하는 팀은 받은 이벤트의 것만 쓰고 지어내지 않는다", () => {
    expect(
      voiceStatus({
        ...base,
        phase: "sending",
        team: { team: "design", message: "CPU 후보를 고르는 중" },
      }),
    ).toEqual({ kind: "working", label: "설계·분석팀 작업 중", detail: "CPU 후보를 고르는 중" });
    expect(voiceStatus({ ...base, phase: "sending" }).label).toBe("답변 준비 중");
    expect(voiceStatus({ ...base, runStatus: "running" }).label).toBe("에이전트 작업 중");
  });

  it("오류와 한도를 먼저 보이고 이유를 설명 줄에 적는다", () => {
    expect(
      voiceStatus({
        ...base,
        ...listeningMic,
        phase: "error",
        error: "받아쓰기 사용량이 많아 잠시 쉬어야 합니다.",
        errorKind: "limit",
      }),
    ).toEqual({
      kind: "limited",
      label: "이용 제한",
      detail: "받아쓰기 사용량이 많아 잠시 쉬어야 합니다.",
    });
    expect(kind({ chatError: "이 상담의 대화 한도에 도달했습니다.", chatLimited: true })).toBe(
      "limited",
    );
    expect(
      voiceStatus({ ...base, chatError: "상담 서버가 요청을 처리하지 못했습니다." }).label,
    ).toBe("상담 요청 실패");
    // 음성 쪽이 넘겨받은 오류가 상담 요청 실패면 같은 이름으로, 받아쓰기 오류는 연결 오류로 알립니다.
    const failed = "상담 서버가 요청을 처리하지 못했습니다.";
    expect(voiceStatus({ ...base, error: failed, chatError: failed }).label).toBe("상담 요청 실패");
    expect(
      voiceStatus({ ...base, error: "마이크를 열 수 없습니다.", chatError: failed }).label,
    ).toBe("연결 오류");
    // 듣는 중이면 지난 대화 오류보다 지금 듣는 상태를 보입니다.
    expect(kind({ ...listeningMic, chatError: "상담 서버가 요청을 처리하지 못했습니다." })).toBe(
      "listening",
    );
  });

  it("어느 상품인지 되물은 뒤에는 고객 답을 기다리고, 고객 말이 들리면 인식 중이다", () => {
    expect(voiceStatus({ ...base, ...listeningMic, confirming: true })).toEqual({
      kind: "listening",
      label: "듣는 중",
      detail: "어느 상품인지 말씀하시거나 아래에서 골라 주세요",
    });
    expect(kind({ micEnabled: true, phase: "transcribing", confirming: true, heard: true })).toBe(
      "recognizing",
    );
    expect(kind({ confirming: true })).toBe("awaiting");
  });

  it("답을 읽는 동안 마이크가 어떤지 알린다", () => {
    const reading: VoiceStatusInput = {
      ...base,
      phase: "speaking",
      speakingKind: "content",
      audible: true,
      micEnabled: true,
    };
    expect(voiceStatus(reading).detail).toBe("마이크 켜짐 · 답 읽기가 끝나면 다시 들어요");
    expect(voiceStatus({ ...reading, bargeIn: true }).detail).toBe(
      "마이크 켜짐 · 말씀하시면 읽기를 멈춰요",
    );
    expect(voiceStatus({ ...reading, micEnabled: false }).detail).toBe("그만 읽기를 누르면 멈춰요");
  });

  it("누르고 말하기의 녹음과 글로 바꾸기를 나눈다", () => {
    expect(kind({ recording: true })).toBe("listening");
    expect(kind({ converting: true })).toBe("recognizing");
    expect(kind({ preparing: true })).toBe("preparing");
  });

  it("끝내기를 누르면 음성 중단과 끝낸 안내를 보인다", () => {
    const ended = voiceStatus({
      ...base,
      interruption: "stopped",
      notice: "음성 상담을 끝냈어요. 마이크를 누르면 새로 시작해요.",
    });
    expect(ended).toMatchObject({ kind: "stopped", label: "음성 중단" });
    expect(ended.detail).toContain("끝냈어요");
  });

  it("업무팀이 고객 답을 기다리면 추가 질문 대기로 보인다", () => {
    expect(voiceStatus({ ...base, runStatus: "needs_input" })).toMatchObject({
      kind: "awaiting",
      label: "추가 질문 대기",
    });
    expect(kind({ runStatus: "completed" })).toBe("awaiting");
  });

  it("답을 기다리는 동안에도 듣는다는 것과 들은 말의 처리를 알린다", () => {
    const waiting = { phase: "sending", micEnabled: true, waitHearing: true } as const;
    expect(voiceStatus({ ...base, ...waiting })).toMatchObject({
      kind: "answering",
      detail: "마이크 켜짐 · 기다리는 동안 취소나 다음 질문을 말씀하셔도 돼요",
    });
    expect(voiceStatus({ ...base, ...waiting, heard: true })).toMatchObject({
      kind: "recognizing",
      label: "말씀 인식 중",
    });
    expect(voiceStatus({ ...base, ...waiting, quietReply: true })).toMatchObject({
      kind: "listening",
      detail: "앞 답은 오면 화면에만 둬요. 다음 질문을 말씀하셔도 돼요",
    });
    expect(voiceStatus({ ...base, ...waiting, quietReply: true, queued: true }).detail).toBe(
      "앞 답이 오면 방금 말씀을 이어서 보내요",
    );
    // 듣지 못하는 동안(설계 수정으로 잠김)에는 예전처럼 답이 나온 뒤 다시 듣는다고 알립니다.
    expect(voiceStatus({ ...base, phase: "sending", micEnabled: true }).detail).toBe(
      "마이크 켜짐 · 답이 나오면 다시 들어요",
    );
  });
});
