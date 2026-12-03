import type { components } from "../../../api/pcSchema";

export const ADMIN_COMPANIES = {
  pc: "가상전자",
  interior: "인테리어 기업",
} as const;

export type AdminDomain = keyof typeof ADMIN_COMPANIES;
export type AdminSession = components["schemas"]["PcAdminSessionOut" | "InteriorAdminSessionOut"];

const ADMIN_ENDPOINTS = {
  pc: { prefix: "/api/pc-admin", requestHeader: "X-PC-Admin-Request" },
  interior: { prefix: "/api/interior-admin", requestHeader: "X-Interior-Admin-Request" },
} satisfies Record<AdminDomain, { prefix: string; requestHeader: string }>;

export class AdminRequestError extends Error {
  constructor(readonly status: number) {
    super(`Admin request failed (${status})`);
  }
}

export function isAdminAccessError(error: unknown): error is AdminRequestError {
  return error instanceof AdminRequestError && (error.status === 401 || error.status === 403);
}

interface AdminRequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: object;
  signal?: AbortSignal;
}

export async function requestAdmin(
  domain: AdminDomain,
  path: string,
  { method = "GET", body, signal }: AdminRequestOptions = {},
) {
  const { prefix, requestHeader } = ADMIN_ENDPOINTS[domain];
  const headers = new Headers();
  if (method !== "GET") headers.set(requestHeader, "1");
  if (body) headers.set("Content-Type", "application/json");
  const response = await fetch(prefix + path, {
    method,
    headers,
    credentials: "same-origin",
    cache: "no-store",
    body: body ? JSON.stringify(body) : undefined,
    signal,
  });
  if (!response.ok) throw new AdminRequestError(response.status);
  return response;
}

export async function getAdminSession(
  domain: AdminDomain,
  signal?: AbortSignal,
): Promise<AdminSession> {
  const response = await requestAdmin(domain, "/session", { signal });
  return response.json();
}

export async function loginAdmin(
  domain: AdminDomain,
  loginId: string,
  password: string,
): Promise<AdminSession> {
  const body: components["schemas"]["PcAdminLoginIn"] = { login_id: loginId, password };
  const response = await requestAdmin(domain, "/session", { method: "POST", body });
  return response.json();
}
