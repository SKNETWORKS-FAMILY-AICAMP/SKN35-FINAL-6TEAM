import { StatusText } from "../components/AdminParts";
import { PENDING, pageLabel, type AdminPage } from "./adminMenu";

/** 서버 기능이 아직 없는 화면. 가짜 숫자 대신 무엇을 볼 화면인지와 지금 상태를 적는다. */
export function PendingPage({ page }: { page: Exclude<AdminPage, "today"> }) {
  const text = PENDING[page];
  return (
    <div className="adm-page">
      <header className="adm-page-head">
        <h2>{pageLabel(page)}</h2>
        <p>{text.purpose}</p>
      </header>
      <section className="adm-panel adm-pending" aria-label="연결 상태">
        <div className="adm-panel-body">
          <StatusText tone="idle">연결 전</StatusText>
          <p>{text.now}</p>
        </div>
      </section>
    </div>
  );
}
