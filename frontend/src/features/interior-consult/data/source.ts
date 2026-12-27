import type { Client, MethodResponse } from "openapi-fetch";
import type { components, paths } from "../../../api/pcSchema";
/** 가구 화면이 상품과 상담 답을 얻는 곳. 예시 상품과 상담 서버가 같은 모양을 따른다. */
import type { VoiceServer } from "../../chat/serverSpeech";
import type { BedroomPlan } from "../layout";
import type { Product, Role } from "../types";

export interface SourceNote {
  title: string;
  url?: string | null;
  text?: string | null;
}

export interface Ask {
  question: string;
  sessionId: string;
  turnId: string;
  screenNote?: string | null;
  /** 서버가 지난 답에 함께 준 조건. 뜻을 풀지 않고 그대로 돌려준다 */
  memory: Answer["memory"] | null;
  plan: BedroomPlan | null;
}

export type Answer = MethodResponse<Client<paths>, "post", "/api/interior-consult/messages">;

export type Purchase = MethodResponse<Client<paths>, "post", "/api/interior-consult/purchases">;
export type PurchaseInput = components["schemas"]["FurniturePurchaseIn"];
export type Transcript = MethodResponse<
  Client<paths>,
  "get",
  "/api/interior-consult/sessions/{session_id}/messages"
>;

export interface InteriorSource {
  transcript?: (sessionId: string) => Promise<Transcript>;
  confirm?: (input: PurchaseInput) => Promise<string>;
  purchase?: (input: PurchaseInput) => Promise<Purchase>;
  purchases?: (offset: number, limit: number) => Promise<Purchase[]>;
  /** 열린 상담을 끝낸다. 기록이 없는 상담이면 아무것도 하지 않는다 */
  complete?: (sessionId: string) => Promise<void>;
  kind: "example" | "live";
  products(role: Role, signal?: AbortSignal): Promise<Product[]>;
  /** 없으면 상담 자료로 답하지 못한다 */
  ask: ((input: Ask) => Promise<Answer>) | null;
  /** 답을 읽고 고객 말을 받아쓰는 서버 음성. 없으면 브라우저 음성만 쓴다 */
  voice?: VoiceServer;
}

export class SourceError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}
