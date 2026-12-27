import { afterEach, describe, expect, it, vi } from "vitest";
import { consultationApi, guardConsultation } from "../../../api/customerSession";
import { apiSource } from "./apiSource";
import { snapshotSource } from "./snapshotSource";

describe("가구 상담의 서버 음성", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("로그인한 상담만 서버 음성을 쓰고, 예시 화면에는 주소가 없다", () => {
    expect(apiSource.voice?.base).toBe("/api/interior-consult/voice");
    expect(snapshotSource.voice).toBeUndefined();
  });

  it("요청의 내용은 그대로 두고 가구 화면의 확인 헤더를 더한다", async () => {
    const fetch = vi.fn<typeof globalThis.fetch>(async () => new Response());
    vi.stubGlobal("fetch", fetch);
    await apiSource.voice?.fetch?.("/speech", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    const [url, init] = fetch.mock.calls[0];
    const headers = new Headers(init?.headers);
    expect([url, init?.method, init?.body]).toEqual(["/speech", "POST", "{}"]);
    expect(headers.get("Content-Type")).toBe("application/json");
    expect(headers.get("X-Buildwise-Customer-Request")).toBe("1");
  });

  it("계정을 확인하는 동안에는 상담 요청과 음성 요청을 모두 보내지 않는다", async () => {
    const fetch = vi.fn<typeof globalThis.fetch>(async () => Response.json({ items: [] }));
    vi.stubGlobal("fetch", fetch);
    const release = guardConsultation(() => {
      throw new Error("확인 중");
    });
    const products = () =>
      consultationApi.GET("/api/interior-consult/products", {
        baseUrl: "http://localhost",
        params: { query: { role: "bed" } },
        fetch,
      });
    await expect(products()).rejects.toThrow("확인 중");
    await expect(apiSource.voice?.fetch?.("/speech")).rejects.toThrow("확인 중");
    expect(fetch).not.toHaveBeenCalled();

    release();
    await products();
    await apiSource.voice?.fetch?.("/speech");
    expect(fetch).toHaveBeenCalledTimes(2);
  });
});
