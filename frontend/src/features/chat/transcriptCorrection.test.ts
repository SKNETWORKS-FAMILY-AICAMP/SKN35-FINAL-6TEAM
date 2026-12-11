import { describe, expect, it, vi } from "vitest";
import { createTranscriptCorrector } from "./transcriptCorrection";

const ENDPOINT = "/api/pc-consult/sessions/s/transcript-correction";

function reply(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status }));
}

describe("createTranscriptCorrector", () => {
  it("sends the heard text and returns the corrected text", async () => {
    const fetch = vi.fn(() => reply({ text: "고성능 피씨", corrected: true }));
    const correct = createTranscriptCorrector({ endpoint: ENDPOINT, fetch });
    await expect(correct("보성능 피씨")).resolves.toBe("고성능 피씨");
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(ENDPOINT);
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("same-origin");
    expect(JSON.parse(init.body as string)).toEqual({ text: "보성능 피씨" });
  });

  it("keeps the heard text when the server fails, answers oddly or the network breaks", async () => {
    const failing = createTranscriptCorrector({
      endpoint: ENDPOINT,
      fetch: () => reply({ detail: "x" }, 503),
    });
    await expect(failing("보성능")).resolves.toBe("보성능");
    const odd = createTranscriptCorrector({
      endpoint: ENDPOINT,
      fetch: () => reply({ text: " " }),
    });
    await expect(odd("보성능")).resolves.toBe("보성능");
    const broken = createTranscriptCorrector({
      endpoint: ENDPOINT,
      fetch: () => Promise.reject(new TypeError("offline")),
    });
    await expect(broken("보성능")).resolves.toBe("보성능");
  });

  it("gives up after the time limit and keeps the heard text", async () => {
    vi.useFakeTimers();
    try {
      const fetch = vi.fn(
        (_url: RequestInfo | URL, init?: RequestInit) =>
          new Promise<Response>((_resolve, reject) => {
            init?.signal?.addEventListener("abort", () =>
              reject(new DOMException("aborted", "AbortError")),
            );
          }),
      );
      const correct = createTranscriptCorrector({ endpoint: ENDPOINT, fetch, timeoutMs: 100 });
      const result = correct("보성능");
      await vi.advanceTimersByTimeAsync(100);
      await expect(result).resolves.toBe("보성능");
    } finally {
      vi.useRealTimers();
    }
  });
});
