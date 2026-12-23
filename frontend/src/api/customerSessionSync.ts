import { parseCustomerStorefront, type CustomerStorefront } from "./customerSession";

/**
 * 같은 브라우저의 한 탭이 로그아웃하면 쿠키가 지워져 다른 탭의 로그인도 함께 끝난다.
 * 탭끼리 알려서 화면이 서버 상태와 어긋난 채 남지 않게 한다.
 */
const CHANNEL = "buildwise-customer-session";
let channel: BroadcastChannel | null | undefined;

function bus() {
  if (channel === undefined)
    channel = typeof BroadcastChannel === "function" ? new BroadcastChannel(CHANNEL) : null;
  return channel;
}

/** 이 탭에서 로그아웃을 마쳤다고 다른 탭에 알린다. 보낸 탭에는 돌아오지 않는다. */
export function announceCustomerLogout(storefront: CustomerStorefront) {
  bus()?.postMessage({ type: "logout", storefront });
}

/** 다른 탭의 로그아웃 소식을 받는다. 돌려주는 함수로 구독을 끝낸다. */
export function onCustomerLogout(listener: (storefront: CustomerStorefront) => void) {
  const target = bus();
  if (!target) return () => {};
  const receive = (event: MessageEvent) => {
    const data = event.data as { type?: unknown; storefront?: unknown } | null;
    const storefront = parseCustomerStorefront(
      typeof data?.storefront === "string" ? data.storefront : null,
    );
    if (data?.type === "logout" && storefront) listener(storefront);
  };
  target.addEventListener("message", receive);
  return () => target.removeEventListener("message", receive);
}
