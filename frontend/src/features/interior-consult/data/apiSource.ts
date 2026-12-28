/** 로그인한 가구점 고객의 상품, 대화와 구매 내역. */
import { consultationApi as api, consultationFetch } from "../../../api/customerSession";
import type { components } from "../../../api/pcSchema";
import { blockedNotice } from "./blockedNotice";
import { SourceError, type InteriorSource } from "./source";

const PRODUCTS_FAILED = "판매점의 상품을 불러올 수 없습니다. 잠시 후 다시 불러와 주세요.";
function answerError(status: number, detail: unknown): string {
  const blocked = blockedNotice(status, detail);
  if (blocked) return blocked;
  if (status === 422) return "질문을 알아듣지 못했어요. 조금 짧게 나눠서 적어 주세요.";
  if (status !== 503) return "상담 서버가 답하지 못했어요. 상품 고르기와 배치는 계속할 수 있어요.";
  if (detail === "상담 자료를 아직 연결하지 않았습니다.")
    return "상담 자료를 불러오지 못했어요. 잠시 후 다시 시도해 주세요.";
  if (detail === "판매점의 상담·구매 기록에 연결할 수 없습니다. 다시 시도해 주세요.")
    return "대화 기록에 연결할 수 없어요. 잠시 후 다시 시도해 주세요.";
  if (
    typeof detail === "string" &&
    /^(?:OpenAI |(?:로컬 가구 )?상담 모델|답변 본문이나 인용한 출처)/.test(detail)
  )
    return "상담 모델에서 답변을 받지 못했어요. 잠시 후 다시 시도해 주세요.";
  return "상담 모델, 자료 또는 대화 저장소에 연결할 수 없습니다. 다시 시도해 주세요.";
}

/**
 * 손님 말이 실린 요청은 계정을 확인하는 동안 보내지 않는다. 설정 조회(GET)는 실린 말이 없고 화면을 열 때 한 번만
 * 부르므로 막지 않는다. 막으면 새로 고칠 때까지 브라우저 음성으로 남는다.
 */
const voiceFetch: typeof fetch = (input, init) => {
  if (!init?.method || init.method === "GET") return fetch(input, init);
  const headers = new Headers(init.headers);
  headers.set("X-Buildwise-Customer-Request", "1");
  return consultationFetch(input, { ...init, headers });
};

export const apiSource: InteriorSource = {
  kind: "live",
  voice: { base: "/api/interior-consult/voice", fetch: voiceFetch, koreanNames: true },
  async transcript(sessionId) {
    const { data, response } = await api.GET(
      "/api/interior-consult/sessions/{session_id}/messages",
      { params: { path: { session_id: sessionId } } },
    );
    if (!data) throw new SourceError(response.status, "상담 기록을 불러올 수 없습니다.");
    return data;
  },
  async complete(sessionId) {
    const { response } = await api.POST("/api/interior-consult/sessions/{session_id}/complete", {
      params: {
        path: { session_id: sessionId },
        header: { "X-Buildwise-Customer-Request": "1" },
      },
    });
    if (!response.ok && response.status !== 404)
      throw new SourceError(response.status, "상담을 끝내지 못했습니다. 다시 시도해 주세요.");
  },
  async confirm(input) {
    const { data, response, error } = await api.POST("/api/interior-consult/quotes/confirm", {
      params: { header: { "X-Buildwise-Customer-Request": "1" } },
      body: input,
    });
    if (!data)
      throw new SourceError(
        response.status,
        blockedNotice(response.status, error?.detail) ??
          (response.status === 409
            ? "상품 가격이나 재고가 변경됐습니다. 상품을 다시 골라 주세요."
            : "견적을 확인하지 못했습니다. 다시 시도해 주세요."),
      );
    return data;
  },
  async purchase(input) {
    const { data, response, error } = await api.POST("/api/interior-consult/purchases", {
      params: { header: { "X-Buildwise-Customer-Request": "1" } },
      body: input,
    });
    if (!data)
      throw new SourceError(
        response.status,
        blockedNotice(response.status, error?.detail) ??
          (response.status === 409 && typeof error?.detail === "string"
            ? error.detail
            : "구매 내역을 저장하지 못했습니다. 다시 시도해 주세요."),
      );
    return data;
  },
  async purchases(offset, limit) {
    const { data, response } = await api.GET("/api/interior-consult/purchases", {
      params: { query: { offset, limit } },
    });
    if (!data) throw new SourceError(response.status, "구매 내역을 불러올 수 없습니다.");
    return data;
  },
  async products(role, signal) {
    const { data, response } = await api.GET("/api/interior-consult/products", {
      params: { query: { role } },
      signal,
    });
    if (!data) throw new SourceError(response.status, PRODUCTS_FAILED);
    return data.items.map((item) => ({ ...item, price_note: data.price_note }));
  },
  async ask({ question, memory, plan, sessionId, turnId, screenNote }) {
    const { data, response, error } = await api.POST("/api/interior-consult/messages", {
      params: { header: { "X-Buildwise-Customer-Request": "1" } },
      body: {
        question,
        memory: memory as components["schemas"]["FurnitureMemory"] | null,
        plan,
        session_id: sessionId,
        turn_id: turnId,
        screen_note: screenNote,
      },
    });
    if (!data) throw new SourceError(response.status, answerError(response.status, error?.detail));
    return data;
  },
};
