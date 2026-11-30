import { describe, expect, it, vi } from "vitest";
import { TranscriptionCancelled, createServerTranscriber } from "./serverTranscription";

function fakeRecorder() {
  const recorder = {
    state: "inactive",
    mimeType: "audio/webm;codecs=opus",
    ondataavailable: null as ((event: { data: Blob }) => void) | null,
    onstop: null as (() => void) | null,
    start: vi.fn(() => {
      recorder.state = "recording";
    }),
    stop: vi.fn(() => {
      recorder.ondataavailable?.({ data: new Blob(["0123456789"], { type: "audio/webm" }) });
      recorder.state = "inactive";
      recorder.onstop?.();
    }),
  };
  return recorder;
}

function setup(response: () => Promise<Response>) {
  const track = { stop: vi.fn() };
  const recorder = fakeRecorder();
  const fetch = vi.fn<typeof globalThis.fetch>(response);
  const transcriber = createServerTranscriber({
    endpoint: "/api/pc-consult/sessions/s1/transcription",
    fetch,
    getStream: async () => ({ getTracks: () => [track] }),
    createRecorder: () => recorder,
  });
  return { transcriber, recorder, fetch, track };
}

const json = (status: number, body: unknown) =>
  Promise.resolve(new Response(JSON.stringify(body), { status }));

describe("createServerTranscriber", () => {
  it("녹음을 한 번에 보내고 받은 글을 돌려준다. 마이크는 바로 놓는다", async () => {
    const { transcriber, fetch, track } = setup(() => json(200, { text: " 견적 보여 줘 " }));
    await transcriber.start(() => {});
    await expect(transcriber.stop()).resolves.toBe("견적 보여 줘");
    expect(track.stop).toHaveBeenCalledOnce();
    const [url, init] = fetch.mock.calls[0];
    expect(url).toBe("/api/pc-consult/sessions/s1/transcription");
    expect(init?.method).toBe("POST");
    expect((init?.headers as Record<string, string>)["Content-Type"]).toBe("audio/webm");
    expect(init?.body).toBeInstanceOf(Blob);
  });

  it("서버 상태 코드를 한국어 안내로 바꾼다", async () => {
    for (const [status, body, words] of [
      [413, { detail: "x" }, "30초"],
      [429, { detail: "x" }, "잠시"],
      [503, {}, "꺼져"],
      [503, { detail: "받아쓰기 요청이 몰렸습니다." }, "몰렸"],
    ] as const) {
      const { transcriber } = setup(() => json(status, body));
      await transcriber.start(() => {});
      await expect(transcriber.stop()).rejects.toThrow(words);
    }
  });

  it("연결이 안 되면 영어 오류 대신 안내를 준다", async () => {
    const { transcriber } = setup(() => Promise.reject(new TypeError("Failed to fetch")));
    await transcriber.start(() => {});
    await expect(transcriber.stop()).rejects.toThrow("받아쓰기 서버에 연결하지 못했습니다");
  });

  it("취소하면 보내지 않고 마이크를 놓는다", async () => {
    const { transcriber, fetch, track } = setup(() => json(200, { text: "x" }));
    await transcriber.start(() => {});
    transcriber.cancel();
    expect(track.stop).toHaveBeenCalledOnce();
    await expect(transcriber.stop()).resolves.toBe("");
    expect(fetch).not.toHaveBeenCalled();
  });

  it("마이크를 못 쓰면 권한 안내를 준다", async () => {
    const transcriber = createServerTranscriber({
      endpoint: "/t",
      getStream: () => Promise.reject(new Error("NotAllowedError")),
      createRecorder: () => fakeRecorder(),
    });
    await expect(transcriber.start(() => {})).rejects.toThrow("마이크를 허용");
  });
});

describe("끝내기·재클릭과 겹칠 때", () => {
  it("마이크 권한을 기다리는 사이에 취소하면 녹음하지 않고 마이크를 바로 놓는다", async () => {
    const track = { stop: vi.fn() };
    let grant: (stream: { getTracks: () => { stop(): void }[] }) => void = () => {};
    const recorder = fakeRecorder();
    const autoStop = vi.fn();
    const transcriber = createServerTranscriber({
      endpoint: "/t",
      fetch: vi.fn(),
      getStream: () => new Promise((resolve) => (grant = resolve)),
      createRecorder: () => recorder,
      maxMs: 10,
    });
    const started = transcriber.start(autoStop);
    // 기다리는 중에는 두 번째 시작을 받지 않습니다.
    await transcriber.start(autoStop);
    transcriber.cancel();
    grant({ getTracks: () => [track] });
    await expect(started).rejects.toBeInstanceOf(TranscriptionCancelled);
    expect(track.stop).toHaveBeenCalledOnce();
    expect(recorder.start).not.toHaveBeenCalled();
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(autoStop).not.toHaveBeenCalled();
  });

  it("올리는 중에 취소하면 요청을 끊고 취소로 알린다", async () => {
    let seen: AbortSignal | undefined;
    const slow = createServerTranscriber({
      endpoint: "/t",
      fetch: (_url, init) =>
        new Promise((_, reject) => {
          seen = init?.signal ?? undefined;
          init?.signal?.addEventListener("abort", () =>
            reject(Object.assign(new Error("aborted"), { name: "AbortError" })),
          );
        }),
      getStream: async () => ({ getTracks: () => [{ stop: vi.fn() }] }),
      createRecorder: () => fakeRecorder(),
    });
    await slow.start(() => {});
    const sending = slow.stop();
    await new Promise((resolve) => setTimeout(resolve, 0));
    slow.cancel();
    await expect(sending).rejects.toBeInstanceOf(TranscriptionCancelled);
    expect(seen?.aborted).toBe(true);
  });
});
