/** 관리자가 이용을 제한한 고객에게 서버가 403 과 함께 돌려주는 문구. 백엔드 consultation/safety.py 와 같아야 한다. */
export const BLOCKED_NOTICE = "이용이 제한된 계정입니다. 관리자 확인이 필요합니다.";

/** 이용 제한 안내면 그 문구를, 그 밖의 오류면 null 을 돌려준다. 다른 403 은 일반 오류 문구로 둔다. */
export function blockedNotice(status: number, detail: unknown): string | null {
  return status === 403 && detail === BLOCKED_NOTICE ? BLOCKED_NOTICE : null;
}
