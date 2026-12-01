import { useState } from "react";
import { AdminRequestError } from "../../features/pc-consult/seller/adminSession";

export type SubmitResult<T> = { ok: true; data: T } | { ok: false; message: string };

/** 쓰기 요청 하나의 상태. 409 는 '다른 사람이 먼저 바꿈'으로 따로 알려 준다. */
export function useSubmit(onAccessLost: (status: number) => void) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run<T>(
    task: () => Promise<T>,
    messages: Partial<Record<number, string>> = {},
  ): Promise<SubmitResult<T>> {
    setPending(true);
    setError(null);
    try {
      return { ok: true, data: await task() };
    } catch (failure) {
      const status = failure instanceof AdminRequestError ? failure.status : null;
      if (status === 401 || status === 403) {
        onAccessLost(status);
        return { ok: false, message: "" };
      }
      const custom = status !== null ? messages[status] : undefined;
      const message =
        custom ??
        (status === 409
          ? "다른 관리자가 먼저 바꿨습니다. 최신 내용을 확인한 뒤 다시 시도해 주세요."
          : status === 404
            ? "대상을 찾지 못했습니다. 서버에 이 기능이 없거나 이미 지워졌습니다."
            : status === 422
              ? "허용되지 않는 변경입니다."
              : "저장하지 못했습니다. 잠시 뒤 다시 시도해 주세요.");
      setError(message);
      return { ok: false, message };
    } finally {
      setPending(false);
    }
  }

  return { pending, error, run, clearError: () => setError(null) };
}
