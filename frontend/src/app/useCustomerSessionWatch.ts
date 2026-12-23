import { useEffect, useRef } from "react";
import { getCustomerSession, type CustomerStorefront } from "../api/customerSession";
import { onCustomerLogout } from "../api/customerSessionSync";

export type SessionLoss = "other-tab" | "expired";

/** 탭으로 돌아올 때마다 확인하되, 짧은 간격으로 오가면 한 번만 묻는다 */
const RECHECK_MS = 3000;

/**
 * 로그인한 고객 화면이 서버의 로그인 상태와 어긋나지 않게 지킨다.
 * 다른 탭에서 로그아웃했다는 소식을 받거나, 탭으로 돌아왔을 때 서버가 로그인을 모른다고 하면
 * 한 번만 onLost 를 부른다. 네트워크 오류는 로그인 상태를 알 수 없으므로 그대로 둔다.
 */
export function useCustomerSessionWatch(
  storefront: CustomerStorefront | null,
  onLost: (storefront: CustomerStorefront, reason: SessionLoss) => void,
) {
  const latest = useRef(onLost);
  latest.current = onLost;

  useEffect(() => {
    if (!storefront) return;
    let finished = false;
    let checkedAt = 0;
    let pending: AbortController | null = null;
    const lose = (reason: SessionLoss) => {
      if (finished) return;
      finished = true;
      latest.current(storefront, reason);
    };
    const recheck = () => {
      if (finished || document.visibilityState === "hidden") return;
      const now = Date.now();
      if (now - checkedAt < RECHECK_MS) return;
      checkedAt = now;
      pending?.abort();
      const request = new AbortController();
      pending = request;
      getCustomerSession(storefront, request.signal).then(
        (session) => {
          if (!session && !request.signal.aborted) lose("expired");
        },
        () => {},
      );
    };
    const stopListening = onCustomerLogout((from) => {
      if (from === storefront) lose("other-tab");
    });
    window.addEventListener("focus", recheck);
    document.addEventListener("visibilitychange", recheck);
    return () => {
      finished = true;
      pending?.abort();
      stopListening();
      window.removeEventListener("focus", recheck);
      document.removeEventListener("visibilitychange", recheck);
    };
  }, [storefront]);
}
