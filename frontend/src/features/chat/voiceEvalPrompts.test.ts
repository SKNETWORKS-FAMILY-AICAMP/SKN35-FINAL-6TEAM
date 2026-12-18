import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { VOICE_EVAL_PROMPTS } from "./voiceEvalPrompts";

describe("측정 화면 문장", () => {
  it("평가 데이터의 정답 글과 같다", () => {
    const url = new URL("../../../../data/voice_eval/hardware_test.jsonl", import.meta.url);
    const items = readFileSync(url, "utf-8")
      .split("\n")
      .filter(Boolean)
      .map((line) => JSON.parse(line) as { id: string; reference: string });
    expect(VOICE_EVAL_PROMPTS).toEqual(
      items.map((item) => ({ id: item.id, text: item.reference })),
    );
  });
});
