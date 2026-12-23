import { afterEach, describe, expect, it, vi } from "vitest";
import { announceCustomerLogout, onCustomerLogout } from "./customerSessionSync";

const CHANNEL = "buildwise-customer-session";
const opened: BroadcastChannel[] = [];

/** 같은 이름의 다른 채널은 다른 탭 역할을 한다 */
function otherTab() {
  const channel = new BroadcastChannel(CHANNEL);
  opened.push(channel);
  return channel;
}

afterEach(() => {
  opened.splice(0).forEach((channel) => channel.close());
});

describe("탭 간 로그아웃 알림", () => {
  it("다른 탭이 보낸 로그아웃을 같은 판매점이면 받는다", async () => {
    const received = vi.fn();
    const stop = onCustomerLogout(received);
    otherTab().postMessage({ type: "logout", storefront: "pc" });
    await vi.waitFor(() => expect(received).toHaveBeenCalledWith("pc"));
    stop();
  });

  it("모르는 판매점이나 다른 종류의 메시지는 무시한다", async () => {
    const received = vi.fn();
    const stop = onCustomerLogout(received);
    const tab = otherTab();
    tab.postMessage({ type: "logout", storefront: "unknown" });
    tab.postMessage({ type: "login", storefront: "pc" });
    tab.postMessage("logout");
    tab.postMessage(null);
    tab.postMessage({ type: "logout", storefront: "interior" });
    await vi.waitFor(() => expect(received).toHaveBeenCalledWith("interior"));
    expect(received).toHaveBeenCalledTimes(1);
    stop();
  });

  it("구독을 끝내면 더 받지 않는다", async () => {
    const received = vi.fn();
    const stop = onCustomerLogout(received);
    const probe = vi.fn();
    const stopProbe = onCustomerLogout(probe);
    stop();
    otherTab().postMessage({ type: "logout", storefront: "pc" });
    await vi.waitFor(() => expect(probe).toHaveBeenCalledTimes(1));
    expect(received).not.toHaveBeenCalled();
    stopProbe();
  });

  it("알린 쪽 탭에는 되돌아오지 않고 다른 탭에만 간다", async () => {
    const own = vi.fn();
    const stop = onCustomerLogout(own);
    const remote = vi.fn();
    const tab = otherTab();
    tab.addEventListener("message", (event) => remote(event.data));
    announceCustomerLogout("interior");
    await vi.waitFor(() =>
      expect(remote).toHaveBeenCalledWith({ type: "logout", storefront: "interior" }),
    );
    expect(own).not.toHaveBeenCalled();
    stop();
  });
});
