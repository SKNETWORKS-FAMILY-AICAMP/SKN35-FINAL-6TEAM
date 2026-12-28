// 이용 정지를 승인한 기록에 붙는 지금 상태와 되돌리기(관리자만). 예전 AI 에이전트 화면에 있던 기능이다.
import { Say } from "../ui";
import { useState } from "react";
import { api } from "../api";
import { untilText } from "../clock";
import { useData } from "../useData";

export function SuspensionState({
  customer,
  isAdmin,
  toast,
  onError,
}: {
  customer: string;
  isAdmin: boolean;
  toast: (message: string) => void;
  onError: (error: unknown) => void;
}) {
  const url = `/api/admin/agent/customers/${encodeURIComponent(customer)}`;
  const { data, reload } = useData(
    () => api.get<{ restriction: { blocked: boolean; until_at?: string | null } }>(url),
    [url],
    onError,
  );
  const [asking, setAsking] = useState(false);
  if (!data) return null;
  if (!data.restriction.blocked) return <p>지금은 이용할 수 있는 고객입니다.</p>;

  async function revert() {
    try {
      await api.post(`${url}/revert`);
      toast("이용 정지를 되돌렸습니다.");
      setAsking(false);
      await reload();
    } catch (error) {
      onError(error);
    }
  }
  return (
    <>
      <p>
        <Say>
          지금 이용 정지 중입니다.
          {data.restriction.until_at &&
            ` ${untilText.format(new Date(data.restriction.until_at))}까지입니다.`}
        </Say>
      </p>
      {isAdmin &&
        (asking ? (
          <>
            <button type="button" className="act danger" onClick={revert}>
              되돌리기 확정
            </button>
            <button type="button" className="act" onClick={() => setAsking(false)}>
              취소
            </button>
          </>
        ) : (
          <button type="button" className="act" onClick={() => setAsking(true)}>
            정지 되돌리기
          </button>
        ))}
    </>
  );
}
