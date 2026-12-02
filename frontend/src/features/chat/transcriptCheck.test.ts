import { describe, expect, it, vi } from "vitest";
import {
  createTranscriptChecker,
  pickConfirmReply,
  resolveWithOutcome,
  type CheckOutcome,
  type PendingConfirm,
} from "./transcriptCheck";

const PENDING: PendingConfirm = {
  heard: "RTX 5080 Ti",
  question: "말씀하신 RTX 5080 Ti 제품은 찾지 못했어요. RTX 5080, RTX 5070 Ti 중에 어느 쪽인가요?",
  options: [
    { label: "RTX 5080", text: "RTX 5080 가격 알려 주세요" },
    { label: "RTX 5070 Ti", text: "RTX 5070 Ti 가격 알려 주세요" },
  ],
  base: "RTX 5080 Ti 가격 알려 주세요",
  retries: 0,
};

function outcome(partial: Partial<CheckOutcome>): CheckOutcome {
  return {
    text: "",
    confirm: null,
    mentions: [],
    normalized: "",
    llm: "off",
    catalog: "ok",
    serverMs: 1,
    failed: false,
    ...partial,
  };
}

describe("createTranscriptChecker", () => {
  it("서버가 돌려준 보낼 글과 확인 질문을 그대로 넘긴다", async () => {
    const fetch = vi.fn<typeof globalThis.fetch>(async () =>
      Response.json({
        text: "RTX 5070 Ti로요",
        confirm: null,
        mentions: [
          {
            heard: "RTX 5070 Ti",
            status: "linked",
            kind: "gpu",
            product: "RTX 5070 Ti",
            candidates: [],
          },
        ],
        trace: {
          normalized: "RTX 5070 Ti로요",
          llm: "skipped",
          catalog: "ok",
          timings_ms: { total: 3.2 },
        },
      }),
    );
    const check = createTranscriptChecker({ endpoint: "/check", fetch });
    const result = await check("알티엑스 오공칠공 티아이로요");
    expect(result).toMatchObject({
      text: "RTX 5070 Ti로요",
      failed: false,
      llm: "skipped",
      serverMs: 3.2,
    });
    expect(JSON.parse(fetch.mock.calls[0][1]?.body as string)).toEqual({
      text: "알티엑스 오공칠공 티아이로요",
    });
  });

  it("서버 오류·이상한 응답·시간 초과면 받아쓴 글을 그대로 보낸다", async () => {
    const broken = createTranscriptChecker({
      endpoint: "/check",
      fetch: vi.fn(async () => new Response("no", { status: 500 })),
    });
    expect(await broken("오공칠공")).toMatchObject({
      text: "오공칠공",
      confirm: null,
      failed: true,
    });
    const empty = createTranscriptChecker({
      endpoint: "/check",
      fetch: vi.fn(async () => Response.json({ text: " " })),
    });
    expect((await empty("오공칠공")).failed).toBe(true);
    vi.useFakeTimers();
    try {
      const slow = createTranscriptChecker({
        endpoint: "/check",
        timeoutMs: 50,
        fetch: (_url, init) =>
          new Promise((_resolve, reject) => {
            init?.signal?.addEventListener("abort", () =>
              reject(new DOMException("aborted", "AbortError")),
            );
          }),
      });
      const pending = slow("오공칠공");
      await vi.advanceTimersByTimeAsync(60);
      expect(await pending).toMatchObject({ text: "오공칠공", failed: true });
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("pickConfirmReply", () => {
  it("순서로 고른다", () => {
    expect(pickConfirmReply("첫 번째요", PENDING)).toEqual({
      kind: "option",
      option: PENDING.options[0],
    });
    expect(pickConfirmReply("두 번째 거요", PENDING)).toEqual({
      kind: "option",
      option: PENDING.options[1],
    });
    expect(pickConfirmReply("마지막 거", PENDING)).toEqual({
      kind: "option",
      option: PENDING.options[1],
    });
  });

  it("이름으로 고르면 더 긴 이름이 이긴다", () => {
    expect(pickConfirmReply("RTX 5070 Ti 로 할게요", PENDING)).toEqual({
      kind: "option",
      option: PENDING.options[1],
    });
  });

  it("후보가 하나일 때만 '네'를 그 후보로 받는다", () => {
    const single = { ...PENDING, options: [PENDING.options[1]] };
    expect(pickConfirmReply("네 맞아요", single)).toEqual({
      kind: "option",
      option: PENDING.options[1],
    });
    expect(pickConfirmReply("네 맞아요", PENDING)).toBeNull();
  });

  it("아니라고 하면 다시 묻고, 알아듣지 못한 답은 서버 확인으로 넘긴다", () => {
    expect(pickConfirmReply("아니요", PENDING)).toEqual({ kind: "no" });
    expect(pickConfirmReply("오공칠공 티아이요", PENDING)).toBeNull();
    expect(pickConfirmReply("네", { ...PENDING, options: [] })).toBeNull();
  });
});

describe("resolveWithOutcome", () => {
  const linked = (product: string) =>
    outcome({
      mentions: [{ heard: product, status: "linked", kind: "gpu", product, candidates: [] }],
    });

  it("다시 말한 번호가 후보와 같으면 그 후보 글을 쓴다", () => {
    expect(resolveWithOutcome(PENDING, linked("RTX 5070 Ti"))).toBe("RTX 5070 Ti 가격 알려 주세요");
  });

  it("후보에 없는 상품이면 처음 문장에 그 상품을 넣는다", () => {
    expect(resolveWithOutcome(PENDING, linked("RTX 5090"))).toBe("RTX 5090 가격 알려 주세요");
    const garbled = {
      ...PENDING,
      heard: "RTX 오곡칠공 티아이",
      options: [],
      base: "RTX 오곡칠공 티아이로 할게요",
    };
    expect(resolveWithOutcome(garbled, linked("RTX 5070 Ti"))).toBe("RTX 5070 Ti로 할게요");
  });

  it("상품이 없거나 여럿이면 풀지 않는다", () => {
    expect(resolveWithOutcome(PENDING, outcome({}))).toBeNull();
    const two = outcome({
      mentions: [
        { heard: "a", status: "linked", kind: "gpu", product: "RTX 5070", candidates: [] },
        { heard: "b", status: "linked", kind: "gpu", product: "RTX 5080", candidates: [] },
      ],
    });
    expect(resolveWithOutcome(PENDING, two)).toBeNull();
  });
});
