// 시안에는 있지만 아직 옮기지 않은 메뉴. 예시 화면을 실제처럼 보이지 않게, 상태만 알려 준다.
import type { MenuItem } from "../menu";

export function PendingPage({ menu }: { menu: MenuItem }) {
  return (
    <div className="v17">
      <section className="box pending">
        <h2>
          {menu.label} <span className="chip amber">화면 준비 중</span>
        </h2>
        <p>{menu.pending}</p>
        <p className="note">시안 v17의 화면은 다음 단계에서 옮깁니다.</p>
      </section>
    </div>
  );
}
