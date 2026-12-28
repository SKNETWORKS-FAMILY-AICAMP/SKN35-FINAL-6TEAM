import { describe, expect, it } from "vitest";
import { BLOCKED_NOTICE, blockedNotice } from "./blockedNotice";

describe("blockedNotice", () => {
  it("이용 제한 403 이면 서버 문구를 그대로 돌려준다", () => {
    expect(blockedNotice(403, BLOCKED_NOTICE)).toBe(BLOCKED_NOTICE);
  });

  it("다른 403 이나 다른 상태 코드는 일반 오류 문구로 넘긴다", () => {
    expect(blockedNotice(403, "가구 상담 화면에서 다시 요청해 주세요.")).toBeNull();
    expect(blockedNotice(401, BLOCKED_NOTICE)).toBeNull();
    expect(blockedNotice(503, BLOCKED_NOTICE)).toBeNull();
  });

  it("문자열이 아닌 detail 은 무시한다", () => {
    expect(blockedNotice(403, undefined)).toBeNull();
    expect(blockedNotice(403, [{ msg: BLOCKED_NOTICE }])).toBeNull();
  });
});
