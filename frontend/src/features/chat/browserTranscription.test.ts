import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { RecognitionCallbacks, SpeechAdapter } from "./browserSpeech";
import {
  BROWSER_TALK_FINISH_MS,
  BROWSER_TALK_RESTARTS,
  BROWSER_TALK_START_MS,
  createBrowserTranscriber,
} from "./browserTranscription";
import {
  MAX_RECORDING_MS,
  TranscriptionCancelled,
  TranscriptionError,
} from "./serverTranscription";

/** 받아쓰기 회차를 손으로 움직이는 가짜. finish 는 브라우저처럼 남은 글을 확정한 뒤 끝 신호를 보냅니다. */
function fakeAdapter(options: { finish?: boolean; supported?: boolean } = {}) {
  const sessions: { callbacks: RecognitionCallbacks; stopped: boolean }[] = [];
  let onFinish: ((callbacks: RecognitionCallbacks) => void) | null = (callbacks) => {
    callbacks.ended();
  };
  const adapter: SpeechAdapter = {
    recognitionSupported: options.supported ?? true,
    synthesisSupported: true,
    listen(callbacks) {
      const session = { callbacks, stopped: false };
      sessions.push(session);
      return () => {
        session.stopped = true;
      };
    },
    speak: () => () => {},
    voiceLocality: () => "local",
    ...(options.finish === false
      ? {}
      : {
          finish() {
            const live = sessions.at(-1);
            if (live && !live.stopped) onFinish?.(live.callbacks);
          },
        }),
  };
  const last = () => sessions[sessions.length - 1].callbacks;
  return {
    adapter,
    sessions,
    last,
    onFinish: (handler: ((callbacks: RecognitionCallbacks) => void) | null) => {
      onFinish = handler;
    },
  };
}

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("누르고 말하기(브라우저 받아쓰기)", () => {
  it("누른 동안 들은 글을, 보내기를 누르면 브라우저가 확정해 준 데까지 돌려준다", async () => {
    const fake = fakeAdapter();
    const talk = createBrowserTranscriber(fake.adapter);
    const started = talk.start(() => {});
    fake.last().ready?.();
    await started;
    fake.last().result("그래픽카드", "추천해");
    fake.onFinish((callbacks) => {
      callbacks.result("그래픽카드 추천해 주세요", "");
      callbacks.ended();
    });
    await expect(talk.stop()).resolves.toBe("그래픽카드 추천해 주세요");
    expect(fake.sessions[0].stopped).toBe(true);
  });

  it("누르는 동안 받아쓰기가 스스로 끝나면 들은 글을 모아 두고 다시 켠다", async () => {
    const fake = fakeAdapter();
    const talk = createBrowserTranscriber(fake.adapter);
    const started = talk.start(() => {});
    fake.last().ready?.();
    await started;
    fake.last().result("예산은 150만 원", "이고");
    fake.last().ended();
    expect(fake.sessions).toHaveLength(2);
    expect(fake.sessions[0].stopped).toBe(true);
    fake.last().result("게임용이에요", "");
    await expect(talk.stop()).resolves.toBe("예산은 150만 원 이고 게임용이에요");
  });

  it("끝 신호가 늦으면 기다리지 않고 잠정 글까지 보낸다", async () => {
    const fake = fakeAdapter();
    fake.onFinish(null);
    const talk = createBrowserTranscriber(fake.adapter);
    const started = talk.start(() => {});
    fake.last().ready?.();
    await started;
    fake.last().result("메모리는", "얼마나 필요해요");
    const text = talk.stop();
    await vi.advanceTimersByTimeAsync(BROWSER_TALK_FINISH_MS);
    await expect(text).resolves.toBe("메모리는 얼마나 필요해요");
  });

  it("확정을 따로 부탁할 수 없는 받아쓰기면 바로 들은 데까지 보낸다", async () => {
    const fake = fakeAdapter({ finish: false });
    const talk = createBrowserTranscriber(fake.adapter);
    const started = talk.start(() => {});
    fake.last().ready?.();
    await started;
    fake.last().result("네", "");
    await expect(talk.stop()).resolves.toBe("네");
  });

  it("마이크를 열지 못하면 실패로 알리고, 열리지 않은 채 오래 걸려도 실패로 알린다", async () => {
    const denied = fakeAdapter();
    const talk = createBrowserTranscriber(denied.adapter);
    const started = talk.start(() => {});
    denied.last().failed("마이크 권한이 필요합니다.");
    await expect(started).rejects.toBeInstanceOf(TranscriptionError);
    expect(denied.sessions[0].stopped).toBe(true);

    const slow = fakeAdapter();
    const late = createBrowserTranscriber(slow.adapter).start(() => {});
    const settled = expect(late).rejects.toBeInstanceOf(TranscriptionError);
    await vi.advanceTimersByTimeAsync(BROWSER_TALK_START_MS);
    await settled;
  });

  it("받아쓰기가 없는 브라우저면 시작하지 않는다", async () => {
    const talk = createBrowserTranscriber(fakeAdapter({ supported: false }).adapter);
    expect(talk.supported).toBe(false);
    await expect(talk.start(() => {})).rejects.toBeInstanceOf(TranscriptionError);
  });

  it("30초가 지나면 저절로 보내기를 부르고, 다시 켜기가 상한을 넘어도 그렇게 한다", async () => {
    const fake = fakeAdapter();
    const auto = vi.fn();
    const talk = createBrowserTranscriber(fake.adapter);
    const started = talk.start(auto);
    fake.last().ready?.();
    await started;
    await vi.advanceTimersByTimeAsync(MAX_RECORDING_MS);
    expect(auto).toHaveBeenCalledTimes(1);

    const again = fakeAdapter();
    const restarts = vi.fn();
    const other = createBrowserTranscriber(again.adapter);
    const opened = other.start(restarts);
    again.last().ready?.();
    await opened;
    for (let index = 0; index <= BROWSER_TALK_RESTARTS; index++) again.last().ended();
    expect(again.sessions).toHaveLength(1 + BROWSER_TALK_RESTARTS);
    expect(restarts).toHaveBeenCalledTimes(1);
  });

  it("다시 켜기 상한으로 끝난 받아쓰기는 보내기에서 끝 신호를 기다리지 않는다", async () => {
    const fake = fakeAdapter();
    // 끝난 받아쓰기는 확정을 부탁해도 끝 신호를 다시 보내지 않습니다.
    fake.onFinish(null);
    const auto = vi.fn();
    const talk = createBrowserTranscriber(fake.adapter);
    const started = talk.start(auto);
    fake.last().ready?.();
    await started;
    fake.last().result("그래픽카드", "");
    for (let index = 0; index <= BROWSER_TALK_RESTARTS; index++) fake.last().ended();
    expect(auto).toHaveBeenCalledTimes(1);
    let text: string | null = null;
    void talk.stop().then((heard) => {
      text = heard;
    });
    await vi.advanceTimersByTimeAsync(0);
    expect(text).toBe("그래픽카드");
  });

  it("마이크가 열리기 전에 다시 켜기 상한에 닿으면 열지 못한 것으로 한 번만 알린다", async () => {
    const fake = fakeAdapter();
    const auto = vi.fn();
    const talk = createBrowserTranscriber(fake.adapter);
    const started = talk.start(auto);
    const failure = expect(started).rejects.toThrow("마이크를 열지 못했습니다");
    for (let index = 0; index <= BROWSER_TALK_RESTARTS; index++) fake.last().ended();
    await failure;
    expect(auto).not.toHaveBeenCalled();
    expect(fake.sessions.at(-1)?.stopped).toBe(true);
    // 열기를 기다리던 타이머도 치워져 나중에 오류가 또 나지 않습니다.
    await vi.advanceTimersByTimeAsync(BROWSER_TALK_START_MS);
    expect(auto).not.toHaveBeenCalled();
  });

  it("취소하면 보내기를 기다리던 쪽도 취소되고 받아쓰기를 닫는다", async () => {
    const fake = fakeAdapter();
    fake.onFinish(null);
    const talk = createBrowserTranscriber(fake.adapter);
    const started = talk.start(() => {});
    fake.last().ready?.();
    await started;
    fake.last().result("그만", "");
    const text = talk.stop();
    talk.cancel();
    await expect(text).rejects.toBeInstanceOf(TranscriptionCancelled);
    expect(fake.sessions[0].stopped).toBe(true);
  });

  it("일시 오류면 다시 켜고, 권한 오류면 들은 글이 없을 때 그 오류로 알린다", async () => {
    const fake = fakeAdapter({ finish: false });
    const auto = vi.fn();
    const talk = createBrowserTranscriber(fake.adapter);
    const started = talk.start(auto);
    fake.last().ready?.();
    await started;
    fake.last().failed("연결이 끊겼습니다.", true);
    expect(fake.sessions).toHaveLength(2);
    fake.last().failed("마이크 권한이 필요합니다.");
    expect(auto).toHaveBeenCalledTimes(1);
    await expect(talk.stop()).rejects.toThrow("마이크 권한이 필요합니다.");
  });
});
