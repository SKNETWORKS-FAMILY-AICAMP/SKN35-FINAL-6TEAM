import { useCallback, useEffect, useState } from "react";
import {
  AdminRequestError,
  isAdminAccessError,
  requestAdmin,
  type AdminDomain,
} from "../../features/pc-consult/seller/adminSession";

export type ResourceState<T> =
  | { status: "loading" }
  | { status: "ready"; data: T; loadedAt: number; refreshFailed: boolean }
  /** 서버에 이 기능이 아직 없다(404). 0 이나 빈 목록으로 보이지 않는다 */
  | { status: "unavailable" }
  | { status: "error"; httpStatus: number | null };

interface Options {
  /** 0 이면 한 번만 읽는다. 탭이 숨겨지면 멈추고 다시 보이면 바로 읽는다 */
  pollMs?: number;
  onAccessLost: (status: number) => void;
}

/**
 * 관리자 API 하나를 읽는다. 요청 키(도메인·경로·다시 읽기 횟수)가 맞는 결과만 보이고,
 * 다시 읽다 실패하면 마지막 성공 값을 둔 채 refreshFailed 를 켠다.
 */
export function useAdminResource<T>(
  domain: AdminDomain,
  path: string | null,
  { pollMs = 0, onAccessLost }: Options,
) {
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{ key: string; state: ResourceState<T> } | null>(null);
  const key = JSON.stringify([domain, path]);
  const reload = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    let timer: number | undefined;

    async function load() {
      try {
        const response = await requestAdmin(domain, path!, { signal: controller.signal });
        const data: T = await response.json();
        if (controller.signal.aborted) return;
        setResult({
          key,
          state: { status: "ready", data, loadedAt: Date.now(), refreshFailed: false },
        });
      } catch (error) {
        if (controller.signal.aborted) return;
        if (isAdminAccessError(error)) {
          onAccessLost(error.status);
          return;
        }
        const httpStatus = error instanceof AdminRequestError ? error.status : null;
        setResult((previous) => {
          if (previous?.key === key && previous.state.status === "ready")
            return { key, state: { ...previous.state, refreshFailed: true } };
          if (httpStatus === 404) return { key, state: { status: "unavailable" } };
          return { key, state: { status: "error", httpStatus } };
        });
      } finally {
        schedule();
      }
    }

    function schedule() {
      if (!pollMs || controller.signal.aborted) return;
      window.clearTimeout(timer);
      if (document.hidden) return;
      timer = window.setTimeout(() => void load(), pollMs);
    }

    function onVisibility() {
      if (!document.hidden && pollMs) {
        window.clearTimeout(timer);
        void load();
      }
    }

    void load();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [domain, path, key, pollMs, onAccessLost, revision]);

  const state: ResourceState<T> =
    !path || result?.key !== key ? { status: "loading" } : result.state;
  return { state, reload };
}
