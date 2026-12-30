// 업무 설정(2026-12-23 사용자 결정): 내 업무 시작·종료 시각과 종료 브리핑이 나오는 때.
// 업무 시각은 로그인한 사람마다 따로 저장한다. 대표 한 사람이 쓸 수도, 부서 담당자가 쓸 수도 있다.
import { CenterBar } from "../components/AgentBar";
import { Say } from "../ui";
import { useState, type FormEvent } from "react";
import type { PageProps } from "../AdminApp";
import { api } from "../api";
import { useData } from "../useData";

interface WorkTime {
  start: string;
  end: string;
  /** 업무 종료 브리핑을 종료 몇 분 전부터 볼지 */
  lead: number;
  /** 업무 종료 브리핑이 시작되는 시각 */
  evening_from: string;
}
const URL = "/api/admin/center/work-time";

function MyWorkTime({ toast, onError }: Pick<PageProps, "toast" | "onError">) {
  const { data, setData } = useData(() => api.get<WorkTime>(URL), [], onError);
  const [draft, setDraft] = useState<{ start?: string; end?: string; lead?: string }>({});
  if (!data) return <p className="empty">불러오는 중…</p>;
  const start = draft.start ?? data.start;
  const end = draft.end ?? data.end;
  const lead = draft.lead ?? String(data.lead);
  const same = start === data.start && end === data.end && lead === String(data.lead);

  async function save(event: FormEvent) {
    event.preventDefault();
    try {
      setData(await api.put<WorkTime>(URL, { start, end, lead: Number(lead) }));
      setDraft({});
      toast("업무 시각을 저장했습니다.");
    } catch (error) {
      onError(error);
    }
  }
  return (
    <section className="box slbox">
      <div className="slhead">
        <h2>내 업무 시각</h2>
      </div>
      <form className="work emform" onSubmit={save}>
        <label>
          업무 시작
          <input
            type="time"
            required
            value={start}
            onChange={(e) => setDraft({ ...draft, start: e.target.value })}
          />
        </label>
        <label>
          업무 종료
          <input
            type="time"
            required
            value={end}
            onChange={(e) => setDraft({ ...draft, end: e.target.value })}
          />
        </label>
        <label>
          종료 브리핑(종료 몇 분 전)
          <input
            type="number"
            required
            min={0}
            max={1439}
            value={lead}
            onChange={(e) => setDraft({ ...draft, lead: e.target.value })}
          />
        </label>
        <button type="submit" className="act go" disabled={same}>
          저장
        </button>
      </form>
      <p className="slsub">
        <Say>
          업무 시작 브리핑은 {data.start}부터, 업무 종료 브리핑은 {data.evening_from}부터 나옵니다.
          그 뒤에 기업 홈이나 센터장 화면을 처음 열 때 만들어 저장합니다.
        </Say>
      </p>
      <p className="slsub">
        <Say>
          이 시각과 브리핑은 내 계정에만 적용됩니다. 종료가 시작보다 이르면 다음 날 끝나는 것으로
          봅니다.
        </Say>
      </p>
    </section>
  );
}

export function WorkTimePage({ tick, toast, onError }: PageProps) {
  return (
    <div className="v17 v2">
      <div className="cshead">
        <h1>업무 설정</h1>
      </div>
      <MyWorkTime toast={toast} onError={onError} />
      {/* 에이전트는 모든 화면과 같은 자리 — 바닥 띠다 (2026-12-30 사용자 지시) */}
      <CenterBar
        area="worktime"
        intro="업무 시각과 오늘 할 일을 함께 봅니다. 궁금한 것을 물어보세요."
        tick={tick}
        toast={toast}
        onError={onError}
      />
    </div>
  );
}
