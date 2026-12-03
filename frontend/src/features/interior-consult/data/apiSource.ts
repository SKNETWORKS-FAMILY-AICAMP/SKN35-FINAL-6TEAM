/** 로그인한 판매점의 상품과 상담 답. 대화 조건은 서버에 남지 않아 받은 값을 다음 질문에 돌려준다. */
import createClient from "openapi-fetch";
import type { components, paths } from "../../../api/pcSchema";
import { SourceError, type InteriorSource } from "./source";

const api = createClient<paths>({ baseUrl: "", credentials: "same-origin", cache: "no-store" });

type Memory = components["schemas"]["FurnitureMemory"];

const PRODUCTS_FAILED = "판매점의 상품을 불러올 수 없습니다. 잠시 후 다시 불러와 주세요.";
const ANSWER_FAILED: Record<number, string> = {
  422: "질문을 알아듣지 못했어요. 조금 짧게 나눠서 적어 주세요.",
  503: "상담 자료를 아직 연결하지 않아 이 질문에는 답하지 못해요. 상품 고르기와 배치, 견적은 계속할 수 있어요.",
};

export const apiSource: InteriorSource = {
  kind: "live",
  async products(role, signal) {
    const { data, response } = await api.GET("/api/interior-consult/products", {
      params: { query: { role } },
      signal,
    });
    if (!data) throw new SourceError(response.status, PRODUCTS_FAILED);
    return data.items.map((item) => ({ ...item, price_note: data.price_note }));
  },
  async ask({ question, memory, plan }) {
    const { data, response } = await api.POST("/api/interior-consult/messages", {
      params: { header: { "X-Buildwise-Customer-Request": "1" } },
      body: { question, memory: memory as Memory | null, plan },
    });
    if (!data)
      throw new SourceError(
        response.status,
        ANSWER_FAILED[response.status] ??
          "상담 서버가 답하지 못했어요. 상품 고르기와 배치는 계속할 수 있어요.",
      );
    return data;
  },
};
