/**
 * 받아쓴 글 교정. 상담 서버가 소리가 비슷해 잘못 받아쓴 낱말(보성능 → 고성능)을 고쳐 돌려줍니다.
 * 늦거나 실패하면 받아쓴 글을 그대로 씁니다. 교정 때문에 상담이 멈추지 않습니다.
 */

export type TranscriptCorrector = (text: string) => Promise<string>;

/** 서버 쪽 공급자 제한 시간(2.2초)에 오가는 시간을 더한 값. 넘으면 받아쓴 글을 그대로 보냅니다. */
export const CORRECTION_TIMEOUT_MS = 2800;

export function createTranscriptCorrector(options: {
  endpoint: string;
  timeoutMs?: number;
  fetch?: typeof fetch;
}): TranscriptCorrector {
  const request = options.fetch ?? ((...args: Parameters<typeof fetch>) => fetch(...args));
  const timeoutMs = options.timeoutMs ?? CORRECTION_TIMEOUT_MS;
  return async (text) => {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const response = await request(options.endpoint, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ text }),
        signal: controller.signal,
      });
      if (!response.ok) return text;
      const body = (await response.json()) as { text?: unknown };
      return typeof body.text === "string" && body.text.trim() ? body.text : text;
    } catch {
      return text;
    } finally {
      clearTimeout(timeout);
    }
  };
}
