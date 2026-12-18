import { useState } from "react";
import type { PageProps } from "../AdminApp";
import { adminMode, adminStorefront } from "../api";
import { Chip, Seg } from "../components/v2";
import { CATEGORY_LABEL, won } from "../format";
import { ledger, type Payment } from "../ledger";
import { useData } from "../useData";
import { FurnitureDataPage } from "./FurnitureDataPage";
import { QuotesPage } from "./QuotesPage";

const PAGE_SIZE = 50;
const paidAt = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul",
  year: "numeric",
  month: "numeric",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hourCycle: "h23",
});

function Receipt({ payment, go }: { payment: Payment; go: PageProps["go"] }) {
  const sum = payment.items.reduce((total, i) => total + i.unit_price * i.quantity, 0);
  const matches = payment.items.length > 0 && sum === payment.total_amount;
  return (
    <>
      <div className="cstitle">
        <h2>결제 상세</h2>
        <Chip tone="green">결제 완료</Chip>
      </div>
      <dl className="info">
        <dt>구매 고객</dt>
        <dd>
          <button
            type="button"
            className="lnk"
            onClick={() => go("customers", `?customer=${payment.user_id}`)}
          >
            고객 #{payment.user_id}
          </button>
        </dd>
        <dt>결제 시각</dt>
        <dd>
          <time dateTime={payment.paid_at}>{paidAt.format(new Date(payment.paid_at))}</time> (한국
          시간)
        </dd>
        <dt>견적 번호</dt>
        <dd>{payment.quote_id}</dd>
        <dt>상담 번호</dt>
        <dd>{payment.session_id ?? "기존 견적에 기록 없음"}</dd>
        {typeof payment.quote_id === "number" && (
          <>
            <dt>결제 번호</dt>
            <dd>{payment.payment_reference}</dd>
          </>
        )}
      </dl>
      <div className="stnum">
        <p>
          결제 금액<b>{won(payment.total_amount)}</b>
        </p>
        <p>
          품목 합계<b>{won(sum)}</b>
        </p>
        <p>
          금액 대조<b className={matches ? "okay" : "minus"}>{matches ? "일치" : "확인 필요"}</b>
        </p>
      </div>
      <div className="scroll">
        <table className="qtitems" aria-label="구매 상품">
          <thead>
            <tr>
              <th>상품</th>
              <th className="r">수량</th>
              <th className="r">단가</th>
              <th className="r">금액</th>
            </tr>
          </thead>
          <tbody>
            {payment.items.map((item, i) => (
              <tr key={i}>
                <td>
                  {item.name}
                  <small>{CATEGORY_LABEL[item.category] ?? item.category}</small>
                </td>
                <td className="r">{item.quantity}개</td>
                <td className="r">{won(item.unit_price)}</td>
                <td className="r">{won(item.unit_price * item.quantity)}</td>
              </tr>
            ))}
            {!payment.items.length && (
              <tr>
                <td colSpan={4} className="empty">
                  저장된 품목이 없습니다.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}

type ListProps = Pick<PageProps, "go" | "tick" | "onError"> & {
  search: string;
  today: boolean;
  offset: number;
  setOffset: (value: number) => void;
};

function PaymentList({ search, today, offset, setOffset, tick, go, onError }: ListProps) {
  const [selected, setSelected] = useState<Payment["quote_id"] | null>(null);
  const { data, loading, reload } = useData(
    () => ledger.payments(search, today, offset, PAGE_SIZE),
    [search, today, offset, tick],
    onError,
  );
  const rows = data?.payments ?? [];
  const current = rows.find((q) => q.quote_id === selected) ?? rows[0];
  return (
    <div className="st qt">
      <section className="box" aria-label="결제 목록" aria-busy={loading}>
        <div className="cstitle">
          <h2>결제 내역</h2>
          <button className="lnk" type="button" disabled={loading} onClick={reload}>
            새로고침
          </button>
        </div>
        <div className="scroll">
          <table className="sttable qttable">
            <thead>
              <tr>
                <th>상품 · 고객</th>
                <th className="r">결제 금액</th>
                <th>결제 상태</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((q) => (
                <tr key={q.quote_id} className={q === current ? "cur" : ""}>
                  <td>
                    <button
                      type="button"
                      aria-current={q === current}
                      onClick={() => setSelected(q.quote_id)}
                    >
                      <b>
                        {q.items[0]?.name ?? "품목 정보 없음"}
                        {q.items.length > 1 && ` 외 ${q.items.length - 1}종`}
                      </b>
                      <small>
                        고객 #{q.user_id} · {paidAt.format(new Date(q.paid_at))}
                      </small>
                    </button>
                  </td>
                  <td className="r">{won(q.total_amount)}</td>
                  <td>
                    <Chip tone="green">결제 완료</Chip>
                  </td>
                </tr>
              ))}
              {!rows.length && (
                <tr>
                  <td colSpan={3} className="empty">
                    {loading
                      ? "불러오는 중…"
                      : data
                        ? "조건에 맞는 결제가 없습니다."
                        : "결제 내역을 불러오지 못했습니다."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        {(offset > 0 || data?.has_more) && (
          <div className="cstitle">
            <button type="button" disabled={!offset} onClick={() => setOffset(offset - PAGE_SIZE)}>
              이전
            </button>
            <span>{offset / PAGE_SIZE + 1}페이지</span>
            <button
              type="button"
              disabled={!data?.has_more}
              onClick={() => setOffset(offset + PAGE_SIZE)}
            >
              다음
            </button>
          </div>
        )}
      </section>
      <section className="box" aria-live="polite">
        {current ? (
          <Receipt payment={current} go={go} />
        ) : (
          <p className="empty">목록에서 결제를 선택하세요.</p>
        )}
      </section>
    </div>
  );
}

export function PurchasesPage(props: PageProps) {
  const furniture = adminStorefront === "interior";
  const work = furniture ? (
    <FurnitureDataPage kind="purchases" {...props} />
  ) : (
    <QuotesPage {...props} />
  );
  // 발주서·승인함의 숫자 견적 링크는 원래 처리 화면으로 보낸다.
  const [tab, setTab] = useState<"payments" | "work">(() =>
    !furniture && /^\d+$/.test(new URLSearchParams(window.location.search).get("quote") ?? "")
      ? "work"
      : "payments",
  );
  const [today, setToday] = useState(false);
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  if (adminMode !== "team") return work;
  return (
    <>
      <div className="v17 v2">
        <div id="view-payments" className="view">
          <div className="cshead">
            <h1>구매·견적</h1>
            <Seg<"payments" | "work">
              label="조회 항목"
              options={[
                ["payments", "결제 내역"],
                ["work", furniture ? "구매 요청" : "견적 처리"],
              ]}
              value={tab}
              onPick={setTab}
            />
            {tab === "payments" && (
              <>
                <select
                  aria-label="결제 기간"
                  value={today ? "today" : "all"}
                  onChange={(e) => {
                    setToday(e.target.value === "today");
                    setOffset(0);
                  }}
                >
                  <option value="all">전체 기간</option>
                  <option value="today">오늘</option>
                </select>
                <input
                  type="search"
                  aria-label="고객·견적·결제 번호 검색"
                  placeholder="고객·견적·결제 번호 검색"
                  maxLength={191}
                  value={search}
                  onChange={(e) => {
                    setSearch(e.target.value);
                    setOffset(0);
                  }}
                />
              </>
            )}
          </div>
          {tab === "payments" && (
            <PaymentList
              key={`${offset}:${today}:${search.trim()}`}
              {...props}
              search={search.trim()}
              today={today}
              offset={offset}
              setOffset={setOffset}
            />
          )}
        </div>
      </div>
      {tab === "work" && work}
    </>
  );
}
