/** 가구 화면이 상품과 상담 답을 얻는 곳. 예시 상품과 상담 서버가 같은 모양을 따른다. */
import type { BedroomPlan } from "../layout";
import type { Product, Role } from "../types";

export interface SourceNote {
  title: string;
  url?: string | null;
  text?: string | null;
}

export interface Ask {
  question: string;
  /** 서버가 지난 답에 함께 준 조건. 뜻을 풀지 않고 그대로 돌려준다 */
  memory: unknown;
  plan: BedroomPlan | null;
}

export interface Answer {
  text: string;
  sources: SourceNote[];
  memory: unknown;
}

export interface InteriorSource {
  kind: "example" | "live";
  products(role: Role, signal?: AbortSignal): Promise<Product[]>;
  /** 없으면 상담 자료로 답하지 못한다 */
  ask: ((input: Ask) => Promise<Answer>) | null;
}

export class SourceError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}
