import createClient from "openapi-fetch";
import type { components, paths } from "./pcSchema";

const clientOptions = { baseUrl: "", credentials: "same-origin", cache: "no-store" } as const;
const api = createClient<paths>(clientOptions);
// 상담 요청을 잠가도 세션 확인과 재로그인은 가능해야 한다.
export const consultationApi = createClient<paths>(clientOptions);
const consultationChecks = new Set<() => void>();
const checkConsultation = () => consultationChecks.forEach((check) => check());
consultationApi.use({ onRequest: checkConsultation });

/** 상담 요청을 보내기 전에 부를 확인을 건다. 오류를 던지면 보내지 않는다. 돌려준 함수로 푼다. */
export function guardConsultation(check: () => void) {
  consultationChecks.add(check);
  return () => {
    consultationChecks.delete(check);
  };
}

/** 상담 요청과 같은 확인을 거치는 fetch. 응답을 그대로 받아야 하는 음성이 쓴다. */
export const consultationFetch: typeof fetch = async (input, init) => {
  checkConsultation();
  return fetch(input, init);
};

const sessionPath = "/api/customers/{storefront}/session" as const;
const signupPath = "/api/customers/{storefront}/signup" as const;
const writeHeaders = { "X-Buildwise-Customer-Request": "1" };

export type CustomerStorefront =
  paths[typeof sessionPath]["get"]["parameters"]["path"]["storefront"];
export type CustomerSession = components["schemas"]["CustomerSessionOut"];

export function customerOwner(session: CustomerSession) {
  return `${session.company_id}:${session.login_id}`;
}

function customerKey(storefront: CustomerStorefront) {
  return `buildwise.customer.${storefront}`;
}

export function customerChannel(storefront: CustomerStorefront) {
  return typeof BroadcastChannel === "undefined"
    ? null
    : new BroadcastChannel(customerKey(storefront));
}

export function tabOwner(storefront: CustomerStorefront) {
  return sessionStorage.getItem(customerKey(storefront));
}

export function rememberTabOwner(storefront: CustomerStorefront, session: CustomerSession | null) {
  try {
    if (session) sessionStorage.setItem(customerKey(storefront), customerOwner(session));
    else sessionStorage.removeItem(customerKey(storefront));
  } catch {
    // 탭 저장소를 쓸 수 없어도 직접 로그인할 수 있다. 복원 시 읽기 오류는 로그인 화면에서 안내한다.
  }
}

export const CUSTOMER_STOREFRONTS = {
  pc: "PC 판매점",
  interior: "인테리어 판매점",
} satisfies Record<CustomerStorefront, string>;

export function parseCustomerStorefront(value: string | null): CustomerStorefront | null {
  return value === "pc" || value === "interior" ? value : null;
}

export class CustomerRequestError extends Error {
  constructor(readonly status: number) {
    super(`Customer request failed (${status})`);
  }
}

function requireSession({
  data,
  response,
}: {
  data?: CustomerSession;
  response: Response;
}): CustomerSession {
  if (!response.ok || !data) throw new CustomerRequestError(response.status);
  return data;
}

export async function getCustomerSession(storefront: CustomerStorefront, signal: AbortSignal) {
  const response = await api.GET(sessionPath, { params: { path: { storefront } }, signal });
  if (response.response.status === 401) return null;
  return requireSession(response);
}

export async function authenticateCustomer(
  storefront: CustomerStorefront,
  signup: boolean,
  loginId: string,
  password: string,
) {
  const options = {
    params: { path: { storefront }, header: writeHeaders },
    body: { login_id: loginId, password },
  };
  const response = signup
    ? await api.POST(signupPath, options)
    : await api.POST(sessionPath, options);
  const session = requireSession(response);
  rememberTabOwner(storefront, session);
  const channel = customerChannel(storefront);
  channel?.postMessage({ type: "login", owner: customerOwner(session) });
  channel?.close();
  return session;
}

export async function logoutCustomer(storefront: CustomerStorefront) {
  const { response } = await api.DELETE(sessionPath, {
    params: { path: { storefront }, header: writeHeaders },
  });
  if (!response.ok) throw new CustomerRequestError(response.status);
}
export type CustomerProfile = components["schemas"]["CustomerProfileOut"];
export type Consultation = components["schemas"]["ConsultationOut"];
export type ConsultationMessage = components["schemas"]["ConsultationMessageOut"];

function requireData<T>({ data, response }: { data?: T; response: Response }): T {
  if (!response.ok || data === undefined) throw new CustomerRequestError(response.status);
  return data;
}

export async function getCustomerProfile(storefront: CustomerStorefront) {
  return requireData(
    await api.GET("/api/customers/{storefront}/profile", { params: { path: { storefront } } }),
  );
}

export async function getConsultations(storefront: CustomerStorefront) {
  return requireData(
    await api.GET("/api/customers/{storefront}/consultations", {
      params: { path: { storefront } },
    }),
  );
}

export async function getConsultationMessages(storefront: CustomerStorefront, sessionId: string) {
  return requireData(
    await api.GET("/api/customers/{storefront}/consultations/{session_id}/messages", {
      params: { path: { storefront, session_id: sessionId } },
    }),
  );
}

export async function getPcPurchases(offset: number, limit: number) {
  return requireData(
    await api.GET("/api/pc-consult/purchases", { params: { query: { offset, limit } } }),
  );
}
