import { noteServerTime } from "./clock";

const entry = new URLSearchParams(window.location.search);
export const adminStorefront = entry.get("storefront") === "interior" ? "interior" : "pc";
export const adminMode = entry.get("mode") === "team" ? "team" : "demo";
export function adminUrl(path: string): string {
  const url = new URL(path, window.location.origin);
  url.searchParams.set("storefront", adminStorefront);
  return url.pathname + url.search;
}

// 어드민 API 호출 — 같은 출처 /api 를 Vite 프록시가 백엔드로 넘긴다. 세션은 HttpOnly 쿠키.

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(adminUrl(path), {
    method,
    credentials: "same-origin",
    headers: {
      "X-Buildwise-Storefront": adminStorefront,
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  // 서버 시계를 기준으로 삼아, 관리자 PC의 시계를 바꿔도 표시 시각이 흔들리지 않게 한다 (이슈 #199)
  noteServerTime(response.headers);
  if (response.status === 204) return undefined as T;
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = (data as { detail?: unknown } | null)?.detail;
    const message =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? "입력값을 확인해 주세요."
          : `요청이 실패했습니다 (HTTP ${response.status}).`;
    throw new ApiError(response.status, message);
  }
  return data as T;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body ?? {}),
  put: <T>(path: string, body: unknown) => request<T>("PUT", path, body),
  patch: <T>(path: string, body: unknown) => request<T>("PATCH", path, body),
  del: <T>(path: string) => request<T>("DELETE", path),
};
