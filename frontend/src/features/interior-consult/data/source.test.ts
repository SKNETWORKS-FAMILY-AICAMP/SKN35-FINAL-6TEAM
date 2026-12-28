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

  it("계정을 확인하는 동안에는 상담 요청과 손님 말이 실린 음성 요청을 보내지 않는다", async () => {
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
    const read = () => apiSource.voice?.fetch?.("/speech", { method: "POST", body: "{}" });
    await expect(products()).rejects.toThrow("확인 중");
    await expect(read()).rejects.toThrow("확인 중");
    expect(fetch).not.toHaveBeenCalled();

    // 설정 조회는 화면을 열 때 한 번뿐이라 막지 않습니다.
    await apiSource.voice?.fetch?.("/speech", { headers: { Accept: "application/json" } });
    expect(fetch).toHaveBeenCalledTimes(1);

    release();
    await products();
    await read();
    expect(fetch).toHaveBeenCalledTimes(3);
  });
});
