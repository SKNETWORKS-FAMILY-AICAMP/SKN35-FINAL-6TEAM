// 센터장 채팅 안에서 이슈 한 건을 처리한다. 내용·저장은 상담 이슈 화면과 같은 API를 쓴다.
import type { PageProps } from "../AdminApp";
import { api } from "../api";
import { Say, Suggestion } from "../ui";
import { Decide } from "./ApprovalDetail";
import type { TicketDetail } from "../types";
import { useData } from "../useData";

export function TicketCase({
  id,
  staff,
  tick,
  onOpen,
  onDone,
  onError,
}: {
  id: number;
  onOpen: () => void;
  onDone: (message: string) => void;
} & Pick<PageProps, "staff" | "tick" | "onError">) {
  const { data } = useData(
    () => api.get<TicketDetail>(`/api/admin/tickets/${id}`),
    [id, tick],
    onError,
  );
  if (!data) return <p className="body">불러오는 중…</p>;
  const { ticket, handoff } = data;
  const canEdit = staff.role === "ADMIN" || ticket.assignee_id === staff.user_id;
  return (
    <div className="body">
      {handoff && (
        <>
          <h3>손님 요청</h3>
          <p>
            <Say>{handoff.customer_request}</Say>
          </p>
        </>
      )}
      <h3>고객 관리 부서의 처리 제안</h3>
      <Suggestion
        text={ticket.suggestion ?? "제안이 없습니다."}
        sources={ticket.evidence.map((e) => e.title)}
      />
      <button type="button" className="textlink" onClick={onOpen}>
        대화 기록과 담당자 보기 ›
      </button>
      {canEdit ? (
        <Decide
          noteLabel="처리 메모 (선택, 300자까지)"
          actions={[
            {
              label: "처리 완료",
              cls: "go",
              ask: "이 이슈를 완료로 바꿉니다.",
              run: (note) =>
                api.patch(`/api/admin/tickets/${id}`, {
                  status: "DONE",
                  ...(note ? { memo: note } : {}),
                }),
              done: "이슈를 완료로 바꿨습니다.",
            },
          ]}
          onDone={onDone}
          onError={onError}
        />
      ) : (
        <p className="slsub">
          <Say>다른 사용자가 맡은 이슈입니다. 내가 맡은 이슈만 바꿀 수 있습니다.</Say>
        </p>
      )}
    </div>
  );
}
