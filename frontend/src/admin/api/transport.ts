import { requestAdmin, type AdminDomain } from "../../features/pc-consult/seller/adminSession";

/**
 * 화면 견본 모드. 개발 서버에서 `?admin-preview` 를 붙였을 때만 켜진다.
 * 반드시 `import.meta.env.DEV && isPreview()` 꼴로 써서 배포 빌드에서 분기째 빠지게 한다.
 */
export function isPreview() {
  return new URLSearchParams(window.location.search).has("admin-preview");
}

/** 견본 모드면 관리자 API 요청을 예시 데이터 서버가 받도록 fetch 를 감싼다. */
export async function preparePreview() {
  if (import.meta.env.DEV && isPreview()) {
    const preview = await import("../preview/previewApi");
    preview.installPreviewFetch();
    return true;
  }
  return false;
}

export async function readAdmin<T>(domain: AdminDomain, path: string, signal?: AbortSignal) {
  const response = await requestAdmin(domain, path, { signal });
  return (await response.json()) as T;
}

/** 쓰기 요청. 관리자 쓰기 헤더(CSRF)는 requestAdmin 이 붙인다. */
export async function sendAdmin<T>(
  domain: AdminDomain,
  path: string,
  method: "POST" | "PATCH" | "DELETE",
  body?: object,
): Promise<T> {
  const response = await requestAdmin(domain, path, { method, body });
  return response.status === 204 ? (undefined as T) : ((await response.json()) as T);
}
