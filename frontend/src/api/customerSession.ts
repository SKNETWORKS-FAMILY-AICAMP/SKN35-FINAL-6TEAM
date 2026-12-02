import createClient from "openapi-fetch";
import type { components, paths } from "./pcSchema";

const api = createClient<paths>({ baseUrl: "", credentials: "same-origin", cache: "no-store" });
const sessionPath = "/api/customers/{storefront}/session" as const;
const signupPath = "/api/customers/{storefront}/signup" as const;
const writeHeaders = { "X-Buildwise-Customer-Request": "1" };

export type CustomerStorefront =
  paths[typeof sessionPath]["get"]["parameters"]["path"]["storefront"];
export type CustomerSession = components["schemas"]["CustomerSessionOut"];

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
  return requireSession(response);
}

export async function logoutCustomer(storefront: CustomerStorefront) {
  const { response } = await api.DELETE(sessionPath, {
    params: { path: { storefront }, header: writeHeaders },
  });
  if (!response.ok) throw new CustomerRequestError(response.status);
}
