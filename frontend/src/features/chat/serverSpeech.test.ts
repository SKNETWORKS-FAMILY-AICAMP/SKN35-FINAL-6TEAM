import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SpeakCallbacks, SpeakInfo, SpeechAdapter } from "./browserSpeech";
import {
  CIRCUIT_OPEN_MS,
  DUCK_GAIN,
  END_SLACK_MS,
  MAX_PIECE_CHARS,
  REQUEST_TIMEOUT_MS,
  STALL_MS,
  createServerSpeech,
  groupSentences,
  type AudioContextLike,
  type AudioSourceLike,
  type GainNodeLike,
} from "./serverSpeech";

class FakeSource implements AudioSourceLike {
  buffer: { duration: number } | null = null;
  onended: (() => void) | null = null;
  started = false;
  stopped = false;
  connectedTo: unknown = null;
  connect(destination: unknown) {
    this.connectedTo = destination;
    return undefined;
  }
  start() {
    this.started = true;
  }
  stop() {
    this.stopped = true;
  }
}

class FakeContext implements AudioContextLike {
  state = "running";
  currentTime = 0;
  destination = {};
  resumes = 0;
  canResume = true;
  /** true 면 디코딩이 끝나지 않습니다. */
  hang = false;
  sources: FakeSource[] = [];
  resume() {
    this.resumes += 1;
    if (this.canResume) this.state = "running";
    return Promise.resolve();
  }
  decodeAudioData(data: ArrayBuffer) {
    if (this.hang) return new Promise<{ duration: number }>(() => {});
    return Promise.resolve({ duration: data.byteLength / 1000 });
  }
  createBufferSource() {
    const source = new FakeSource();
    this.sources.push(source);
    return source;
  }
}

/** 소리 크기 마디. 줄이기와 되돌리기에 건 목표 값을 남깁니다. */
class FakeGain implements GainNodeLike {
  targets: number[] = [];
  connectedTo: unknown = null;
  gain = {
    value: 1,
    setTargetAtTime: (target: number) => {
      this.targets.push(target);
      this.gain.value = target;
    },
  };
  connect(destination: unknown) {
    this.connectedTo = destination;
    return undefined;
  }
}

class FakeGainContext extends FakeContext {
  gains: FakeGain[] = [];
  createGain() {
    const gain = new FakeGain();
    this.gains.push(gain);
    return gain;
  }
}

interface Call {
  text: string | null;
  signal: AbortSignal | undefined;
  respond: (status: number, bytes?: number, headers?: Record<string, string>) => void;
}

function fakeFetch(status: { enabled: boolean } = { enabled: true }) {
  const calls: Call[] = [];
  const fn = vi.fn((_url: RequestInfo | URL, init?: RequestInit) => {
    if (!init?.method) {
      return Promise.resolve(
        new Response(
          JSON.stringify({ ...status, dictionary: [{ text: "RTX", spoken: "알티엑스" }] }),
          {
            status: 200,
          },
        ),
      );
    }
    return new Promise<Response>((resolve, reject) => {
      const signal = init.signal ?? undefined;
      signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
      calls.push({
        text: JSON.parse(String(init.body)).text,
        signal,
        respond: (code, bytes = 1000, headers = {}) =>
          resolve(
            new Response(code === 200 ? new Uint8Array(bytes) : "실패", { status: code, headers }),
          ),
      });
    });
  });
  return { fn: fn as unknown as typeof fetch, calls };
}

function fakeBrowser() {
  const spoken: { text: string; callbacks: SpeakCallbacks; stopped: boolean }[] = [];
  const adapter: SpeechAdapter = {
    recognitionSupported: true,
    synthesisSupported: true,
    listen: () => () => {},
    speak(text, callbacks) {
      const item = { text, callbacks, stopped: false };
      spoken.push(item);
      return () => {
        item.stopped = true;
      };
    },
    voiceLocality: () => "remote",
  };
  return { adapter, spoken };
}

function events() {
  const log: string[] = [];
  const infos: (SpeakInfo | undefined)[] = [];
  const callbacks: SpeakCallbacks = {
    started: (info) => {
      infos.push(info);
      log.push(`started:${info?.path ?? "?"}${info?.fallback ? ":fallback" : ""}`);
    },
    ended: () => log.push("ended"),
    failed: (reason) => log.push(`failed:${reason}`),
  };
  return { log, infos, callbacks };
}

async function setup(
  options: {
    enabled?: boolean;
    forceBrowser?: boolean;
    gain?: boolean;
    koreanNames?: boolean;
  } = {},
) {
  const context = options.gain ? new FakeGainContext() : new FakeContext();
  const network = fakeFetch({ enabled: options.enabled ?? true });
  const browser = fakeBrowser();
  let clock = 0;
  const speech = createServerSpeech({
    endpoint: "/api/pc-consult/sessions/s1/speech",
    fallback: browser.adapter,
    fetch: network.fn,
    createContext: () => context,
    now: () => clock,
    forceBrowser: options.forceBrowser,
    koreanNames: options.koreanNames,
  });
  const status = await speech.load?.();
  const advance = async (ms: number) => {
    clock += ms;
    await vi.advanceTimersByTimeAsync(ms);
  };
  return { speech, context, network, browser, status, advance };
}

const flush = () => vi.advanceTimersByTimeAsync(0);

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

// 상담 답과 비슷한 길이의 문장들입니다(50자, 34자, 20자).
const FIRST =
  "그래픽카드만 바꿀 때는 먼저 파워 용량이 권장 전력과 맞는지부터 고르는 게 제일 안전해요.";
const SECOND = "지금 쓰시는 파워는 옆면 스티커에 용량이 와트로 적혀 있어요.";
const THIRD = "자세한 내용은 화면에 적어 드렸어요.";

describe("groupSentences", () => {
  it("첫 문장은 바로 읽게 따로 두고, 나머지는 한 번에 이어서 만든다", () => {
    expect(groupSentences([FIRST, SECOND, THIRD, SECOND])).toEqual([
      FIRST,
      `${SECOND} ${THIRD} ${SECOND}`,
    ]);
  });

  it("짧은 문장은 따로 만들지 않고 이웃 문장에 붙인다", () => {
    expect(groupSentences(["네, 맞아요.", FIRST, SECOND])).toEqual([
      `네, 맞아요. ${FIRST}`,
      SECOND,
    ]);
    expect(groupSentences([FIRST, THIRD])).toEqual([`${FIRST} ${THIRD}`]);
  });

  it("붙일 이웃이 없으면 그대로 두고, 문장을 버리거나 순서를 바꾸지 않는다", () => {
    expect(groupSentences([])).toEqual([]);
    expect(groupSentences([THIRD])).toEqual([THIRD]);
    const many = Array.from({ length: 12 }, (_, index) => `${index + 1}번. ${SECOND}`);
    const pieces = groupSentences(many);
    expect(pieces.join(" ")).toBe(many.join(" "));
    expect(Math.max(...pieces.map((piece) => piece.length))).toBeLessThanOrEqual(MAX_PIECE_CHARS);
  });

  it("상한보다 긴 문장도 자르지 않는다", () => {
    const long = "가".repeat(MAX_PIECE_CHARS + 50);
    expect(groupSentences([long, THIRD])).toEqual([long, THIRD]);
  });
});

describe("createServerSpeech", () => {
  it("loads the dictionary and plays the server voice once, start before end", async () => {
    const { speech, context, network, status } = await setup();
    expect(status).toEqual({
      enabled: true,
      dictionary: [{ text: "RTX", spoken: "알티엑스" }],
      transcription: false,
      correction: false,
    });
    expect(speech.voiceLocality?.()).toBe("local");
    const { log, infos, callbacks } = events();
    speech.speak("첫 문장이에요.", callbacks);
    expect(network.calls.map((call) => call.text)).toEqual(["첫 문장이에요."]);
    network.calls[0].respond(200);
    await flush();
    expect(log).toEqual(["started:server"]);
    expect(infos[0]?.fetchMs).toBeGreaterThanOrEqual(0);
    context.currentTime = 1;
    context.sources[0].onended?.();
    context.sources[0].onended?.();
    expect(log).toEqual(["started:server", "ended"]);
  });

  it("keeps prepared sentences when a finished sentence is stopped", async () => {
    const { speech, context, network } = await setup();
    speech.prepare?.("둘째 문장");
    const first = events();
    const stopFirst = speech.speak("첫 문장", first.callbacks);
    network.calls[1].respond(200);
    network.calls[0].respond(200);
    await flush();
    context.sources[0].onended?.();
    stopFirst(); // 훅은 문장이 바뀔 때마다 cleanup 으로 부릅니다.
    const second = events();
    speech.speak("둘째 문장", second.callbacks);
    await flush();
    expect(network.calls).toHaveLength(2);
    expect(second.log).toEqual(["started:server"]);
  });

  it("shares one request between prepare and speak, and between repeated prepares", async () => {
    const { speech, network } = await setup();
    speech.prepare?.("같은 문장");
    speech.prepare?.("같은 문장");
    speech.speak("같은 문장", events().callbacks);
    expect(network.calls).toHaveLength(1);
  });

  it("cancelAll aborts prepared sentences but keeps acks", async () => {
    const { speech, network } = await setup();
    speech.prepare?.("네, 잠시만요.", { keep: true });
    speech.prepare?.("다음 문장");
    speech.cancelAll?.();
    expect(network.calls[0].signal?.aborted).toBe(false);
    expect(network.calls[1].signal?.aborted).toBe(true);
    speech.speak("네, 잠시만요.", events().callbacks);
    speech.speak("다음 문장", events().callbacks);
    expect(network.calls.map((call) => call.text)).toEqual([
      "네, 잠시만요.",
      "다음 문장",
      "다음 문장",
    ]);
  });

  it("stop during playback silences the source and does not report end", async () => {
    const { speech, context, network } = await setup();
    const { log, callbacks } = events();
    const stop = speech.speak("문장", callbacks);
    network.calls[0].respond(200);
    await flush();
    stop();
    expect(context.sources[0].stopped).toBe(true);
    context.sources[0].onended?.();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(log).toEqual(["started:server"]);
  });

  it("falls back to the browser voice when audio cannot resume", async () => {
    const { speech, context, network, browser } = await setup();
    context.state = "suspended";
    context.canResume = false;
    const { log, callbacks } = events();
    speech.speak("문장", callbacks);
    network.calls[0].respond(200);
    await vi.advanceTimersByTimeAsync(300);
    expect(context.resumes).toBe(1);
    expect(context.sources).toHaveLength(0);
    expect(browser.spoken.map((item) => item.text)).toEqual(["문장"]);
    browser.spoken[0].callbacks.started?.();
    browser.spoken[0].callbacks.ended();
    expect(log).toEqual(["started:browser:fallback", "ended"]);
  });

  it("hands over to the browser when the audio clock does not move", async () => {
    const { speech, context, network, browser } = await setup();
    speech.speak("문장", events().callbacks);
    network.calls[0].respond(200);
    await flush();
    await vi.advanceTimersByTimeAsync(STALL_MS);
    expect(context.sources[0].stopped).toBe(true);
    expect(browser.spoken).toHaveLength(1);
  });

  /** 오디오 시계를 실제처럼 움직이며 시간을 보냅니다. */
  async function play(context: FakeContext, ms: number, until = Number.POSITIVE_INFINITY) {
    for (let spent = 0; spent < ms; spent += 100) {
      context.currentTime = Math.min(until, context.currentTime + 0.1);
      await vi.advanceTimersByTimeAsync(100);
    }
  }

  it("ends by watchdog when the clock reached the end but no end signal came", async () => {
    const { speech, context, network, browser } = await setup();
    const { log, callbacks } = events();
    speech.speak("문장", callbacks);
    network.calls[0].respond(200, 2000); // 2초 음성
    await flush();
    await play(context, 2000 + END_SLACK_MS);
    expect(log).toEqual(["started:server", "ended"]);
    expect(browser.spoken).toHaveLength(0);
  });

  it("re-reads the whole sentence with the browser when playback stops halfway", async () => {
    const { speech, context, network, browser } = await setup();
    const { log, callbacks } = events();
    speech.speak("총액은 백팔십만 원입니다.", callbacks);
    network.calls[0].respond(200, 2000);
    await flush();
    await play(context, 1500, 0.5); // 0.5초에서 시계가 멈춤
    expect(context.sources[0].stopped).toBe(true);
    expect(browser.spoken.map((item) => item.text)).toEqual(["총액은 백팔십만 원입니다."]);
    expect(log).toEqual(["started:server"]);
    browser.spoken[0].callbacks.started?.();
    browser.spoken[0].callbacks.ended();
    expect(log).toEqual(["started:server", "started:browser:fallback", "ended"]);
  });

  it("cuts a decode that never finishes at the deadline", async () => {
    const { speech, context, network, browser, advance } = await setup();
    context.hang = true;
    speech.speak("문장", events().callbacks);
    network.calls[0].respond(200);
    await advance(REQUEST_TIMEOUT_MS);
    expect(browser.spoken).toHaveLength(1);
    expect(context.sources).toHaveLength(0);
  });

  it("does not let a request from before the circuit opened close it", async () => {
    const { speech, network, browser } = await setup();
    speech.prepare?.("먼저");
    speech.speak("한도", events().callbacks);
    network.calls[1].respond(429, 0, { "Retry-After": "30" });
    await flush();
    network.calls[0].respond(200);
    await flush();
    speech.speak("다음", events().callbacks);
    expect(network.calls).toHaveLength(2);
    expect(browser.spoken.map((item) => item.text)).toEqual(["한도", "다음"]);
  });

  it("keeps the longer wait when 429 responses overlap", async () => {
    const { speech, network, browser, advance } = await setup();
    speech.speak("하나", events().callbacks);
    speech.speak("둘", events().callbacks);
    network.calls[0].respond(429, 0, { "Retry-After": "30" });
    network.calls[1].respond(429, 0, { "Retry-After": "5" });
    await flush();
    await advance(6000);
    speech.speak("셋", events().callbacks);
    expect(network.calls).toHaveLength(2);
    expect(browser.spoken.at(-1)?.text).toBe("셋");
  });

  it("times out, reads with the browser, and ignores the late response", async () => {
    const { speech, context, network, browser, advance } = await setup();
    const { callbacks } = events();
    speech.speak("문장", callbacks);
    await advance(REQUEST_TIMEOUT_MS);
    expect(network.calls[0].signal?.aborted).toBe(true);
    expect(browser.spoken).toHaveLength(1);
    network.calls[0].respond(200);
    await flush();
    expect(context.sources).toHaveLength(0);
  });

  it("opens the circuit after two provider failures, then closes on a good trial", async () => {
    const { speech, network, browser, advance } = await setup();
    for (const text of ["하나", "둘"]) {
      speech.speak(text, events().callbacks);
      network.calls.at(-1)?.respond(503);
      await flush();
    }
    expect(browser.spoken).toHaveLength(2);
    speech.speak("셋", events().callbacks);
    speech.prepare?.("넷");
    expect(network.calls).toHaveLength(2);
    expect(browser.spoken.map((item) => item.text)).toEqual(["하나", "둘", "셋"]);
    expect(speech.voiceLocality?.()).toBe("remote");
    await advance(CIRCUIT_OPEN_MS);
    speech.prepare?.("미리"); // 시험 중에는 미리 받기를 안 합니다.
    speech.speak("다섯", events().callbacks);
    speech.speak("여섯", events().callbacks);
    expect(network.calls.map((call) => call.text)).toEqual(["하나", "둘", "다섯"]);
    network.calls[2].respond(200);
    await flush();
    speech.prepare?.("일곱");
    expect(network.calls.at(-1)?.text).toBe("일곱");
  });

  it("honours Retry-After on 429 and does not count 422 as an outage", async () => {
    const { speech, network, browser, advance } = await setup();
    speech.speak("거절", events().callbacks);
    network.calls[0].respond(422);
    await flush();
    speech.speak("한도", events().callbacks);
    network.calls[1].respond(429, 0, { "Retry-After": "30" });
    await flush();
    speech.speak("대기", events().callbacks);
    expect(network.calls).toHaveLength(2);
    expect(browser.spoken.map((item) => item.text)).toEqual(["거절", "한도", "대기"]);
    await advance(30_000);
    speech.speak("재시도", events().callbacks);
    expect(network.calls).toHaveLength(3);
  });

  it("uses the browser when the server voice is off, forced off, or the text is too long", async () => {
    for (const options of [{ enabled: false }, { forceBrowser: true }]) {
      const { speech, network, browser, status } = await setup(options);
      expect(status?.enabled).toBe(false);
      speech.prepare?.("문장");
      speech.speak("문장", events().callbacks);
      expect(network.calls).toHaveLength(0);
      expect(browser.spoken).toHaveLength(1);
    }
    const { speech, network, browser } = await setup();
    speech.speak("가".repeat(501), events().callbacks);
    expect(network.calls).toHaveLength(0);
    expect(browser.spoken).toHaveLength(1);
  });

  it("영문 이름을 원문대로 받는 것은 한글 이름을 청하지 않은 서버 음성뿐이다", async () => {
    expect((await setup()).speech.keepsNames?.()).toBe(true);
    for (const options of [{ enabled: false }, { forceBrowser: true }, { koreanNames: true }]) {
      expect((await setup(options)).speech.keepsNames?.()).toBe(false);
    }
  });

  it("브라우저로 넘길 때는 브라우저용 글을 읽는다", async () => {
    const { speech, context, network, browser } = await setup();
    const { callbacks } = events();
    speech.speak("RTX 오공칠공", callbacks, { browserText: "알티엑스 오공칠공" });
    expect(network.calls).toHaveLength(1);
    network.calls[0].respond(200, 2000);
    await flush();
    await play(context, 1500, 0.5); // 0.5초에서 시계가 멈춤
    expect(browser.spoken.map((item) => item.text)).toEqual(["알티엑스 오공칠공"]);

    const off = await setup({ enabled: false });
    off.speech.speak("RTX 오공칠공", events().callbacks, { browserText: "알티엑스 오공칠공" });
    expect(off.browser.spoken.map((item) => item.text)).toEqual(["알티엑스 오공칠공"]);
  });

  it("이어 붙인 글을 브라우저로 넘기면 문장마다 읽고, 시작과 끝은 한 번씩만 알린다", async () => {
    const { speech, browser } = await setup({ enabled: false });
    const { log, callbacks } = events();
    speech.speak(`${FIRST} ${SECOND}`, callbacks);
    expect(browser.spoken.map((item) => item.text)).toEqual([FIRST]);
    browser.spoken[0].callbacks.started?.();
    browser.spoken[0].callbacks.ended();
    expect(browser.spoken.map((item) => item.text)).toEqual([FIRST, SECOND]);
    browser.spoken[1].callbacks.started?.();
    expect(log).toEqual(["started:browser"]);
    browser.spoken[1].callbacks.ended();
    expect(log).toEqual(["started:browser", "ended"]);
  });

  it("브라우저가 이어 붙인 글을 읽는 중에 멈추면 남은 문장을 읽지 않는다", async () => {
    const { speech, browser } = await setup({ enabled: false });
    const { log, callbacks } = events();
    const stop = speech.speak(`${FIRST} ${SECOND}`, callbacks);
    browser.spoken[0].callbacks.started?.();
    stop();
    expect(browser.spoken[0].stopped).toBe(true);
    // 멈춘 뒤에도 브라우저는 끝났다고 알려 올 수 있습니다.
    browser.spoken[0].callbacks.ended();
    expect(browser.spoken).toHaveLength(1);
    expect(log).toEqual(["started:browser"]);
  });

  it("긴 글은 만드는 데 더 걸리므로 그만큼 더 기다린다", async () => {
    const { speech, browser, advance } = await setup();
    speech.speak("가".repeat(160), events().callbacks);
    await advance(REQUEST_TIMEOUT_MS + 2000);
    expect(browser.spoken).toHaveLength(0);
    await advance(1000);
    expect(browser.spoken).toHaveLength(1);
  });

  it("서버 음성은 문장을 묶어 읽고, 꺼져 있으면 문장마다 읽는다", async () => {
    const sentences = [FIRST, SECOND, THIRD];
    expect((await setup()).speech.group?.(sentences)).toEqual([FIRST, `${SECOND} ${THIRD}`]);
    expect((await setup({ enabled: false })).speech.group?.(sentences)).toEqual(sentences);
  });

  it("놓은 뒤 늦게 도착한 미리 받기는 오디오 장치를 다시 열지 않는다", async () => {
    let created = 0;
    const network = fakeFetch();
    const speech = createServerSpeech({
      endpoint: "/api/pc-consult/sessions/s1/speech",
      fallback: fakeBrowser().adapter,
      fetch: network.fn,
      createContext: () => {
        created += 1;
        return new FakeContext();
      },
      now: () => 0,
    });
    await speech.load?.();
    speech.prepare?.("다음 문장입니다.");
    await flush();
    expect(network.calls).toHaveLength(1);
    // 본문을 다 받은 바로 그때 음성 상담을 끝냅니다.
    network.calls[0].respond(200);
    speech.release?.();
    await flush();
    expect(created).toBe(0);
  });

  it("unlock resumes a suspended context inside the user gesture", async () => {
    const { speech, context } = await setup();
    context.state = "suspended";
    speech.unlock?.();
    expect(context.resumes).toBe(1);
    expect(context.state).toBe("running");
  });
});

describe("끼어들기 B: 소리 줄이기와 늦은 소리", () => {
  it("소리 크기 마디를 거쳐 내고, 줄이기와 되돌리기를 그 마디에 건다", async () => {
    const { speech, context, network } = await setup({ gain: true });
    const gains = (context as FakeGainContext).gains;
    speech.speak("문장", events().callbacks);
    network.calls[0].respond(200);
    await flush();
    expect(gains).toHaveLength(1);
    expect(context.sources[0].connectedTo).toBe(gains[0]);
    expect(gains[0].connectedTo).toBe(context.destination);
    expect(gains[0].gain.value).toBe(1);
    speech.duck?.(true);
    speech.duck?.(false);
    expect(gains[0].targets).toEqual([DUCK_GAIN, 1]);
    // 다음 문장도 같은 마디를 거칩니다.
    speech.speak("다음 문장", events().callbacks);
    network.calls[1].respond(200);
    await flush();
    expect(gains).toHaveLength(1);
    expect(context.sources[1].connectedTo).toBe(gains[0]);
  });

  it("소리를 내기 전에 줄였으면 줄인 크기로 시작한다", async () => {
    const { speech, context, network } = await setup({ gain: true });
    speech.duck?.(true);
    speech.speak("문장", events().callbacks);
    network.calls[0].respond(200);
    await flush();
    expect((context as FakeGainContext).gains[0].gain.value).toBe(DUCK_GAIN);
  });

  it("소리 크기 마디를 만들 수 없으면 줄이기 없이 그대로 읽는다", async () => {
    const { speech, context, network } = await setup();
    const { log, callbacks } = events();
    speech.speak("문장", callbacks);
    network.calls[0].respond(200);
    await flush();
    expect(() => speech.duck?.(true)).not.toThrow();
    expect(context.sources[0].connectedTo).toBe(context.destination);
    expect(log).toEqual(["started:server"]);
  });

  it("읽기를 멈춘 뒤에 도착한 앞 문장 소리는 틀지 않는다", async () => {
    const { speech, context, network } = await setup();
    const { log, callbacks } = events();
    const stop = speech.speak("앞 답 문장", callbacks);
    // 끼어들기: 훅은 지금 문장을 멈추고 남은 합성을 거둡니다(cancelSpeech).
    stop();
    speech.cancelAll?.();
    network.calls[0].respond(200);
    await vi.advanceTimersByTimeAsync(10_000);
    expect(context.sources.filter((source) => source.started)).toHaveLength(0);
    expect(log).toEqual([]);
  });
});
