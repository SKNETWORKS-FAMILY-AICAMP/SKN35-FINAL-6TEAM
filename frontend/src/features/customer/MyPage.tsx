import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import {
  CustomerRequestError,
  getConsultationMessages,
  getConsultations,
  getCustomerProfile,
  getPcPurchases,
  type CustomerStorefront,
} from "../../api/customerSession";
import { apiSource } from "../interior-consult/data/apiSource";
import { FurniturePurchaseList } from "../interior-consult/steps/FurnitureHistory";
import { PurchaseList } from "../pc-consult/components/PurchaseHistory";
import { Modal } from "../pc-consult/components/ui";
import type { Purchase } from "../pc-consult/types";
import "./myPage.css";

const TABS = ["상담 이력", "구매 내역", "내 정보"] as const;
/** 창 머리 색은 보는 쪽을 따라간다: 상담 노랑, 구매 민트, 내 정보 연보라 */
const TONE = {
  "상담 이력": "is-history",
  "구매 내역": "is-purchases",
  "내 정보": "is-profile",
} as const;
const STATUS: Record<string, string> = {
  active: "진행 중",
  completed: "상담 완료",
  quote_confirmed: "견적 확정",
};

const when = (value: string) => new Date(value).toLocaleString("ko-KR");

const loadPcPurchases = async (offset: number, limit: number) => {
  try {
    return (await getPcPurchases(offset, limit)) as Purchase[];
  } catch (cause) {
    // 로그인 만료(401)는 그대로 넘기고, 나머지는 화면에 보여도 되는 말로 바꾼다
    if (cause instanceof CustomerRequestError && cause.status !== 401)
      throw new Error("구매 내역을 불러오지 못했습니다.", { cause });
    throw cause;
  }
};

function Loaded<T>({
  load,
  onExpired,
  children,
}: {
  load: () => Promise<T>;
  onExpired: () => void;
  children: (data: T) => ReactNode;
}) {
  const [attempt, setAttempt] = useState(0);
  const [data, setData] = useState<{ value: T } | null>(null);
  const [failed, setFailed] = useState(false);
  const expired = useRef(onExpired);
  expired.current = onExpired;

  useEffect(() => {
    let active = true;
    setData(null);
    setFailed(false);
    load().then(
      (value) => {
        if (active) setData({ value });
      },
      (cause: unknown) => {
        if (!active) return;
        if (cause instanceof CustomerRequestError && cause.status === 401) expired.current();
        else setFailed(true);
      },
    );
    return () => {
      active = false;
    };
  }, [load, attempt]);

  if (failed)
    return (
      <p role="alert" className="my-state is-error">
        불러오지 못했습니다.{" "}
        <button type="button" onClick={() => setAttempt((n) => n + 1)}>
          다시 시도
        </button>
      </p>
    );
  return data ? (
    children(data.value)
  ) : (
    <p role="status" className="my-state is-loading">
      불러오는 중입니다.
    </p>
  );
}

function PastMessages({
  storefront,
  sessionId,
  onExpired,
}: {
  storefront: CustomerStorefront;
  sessionId: string;
  onExpired: () => void;
}) {
  const load = useCallback(
    () => getConsultationMessages(storefront, sessionId),
    [storefront, sessionId],
  );
  return (
    <Loaded load={load} onExpired={onExpired}>
      {(rows) =>
        rows.length ? (
          <ol className="my-messages">
            {rows.map((row, index) => (
              <li key={index} data-role={row.role}>
                <strong>{row.role === "user" ? "나" : "AI 상담 직원"}</strong>
                <p>{row.content}</p>
              </li>
            ))}
          </ol>
        ) : (
          <p className="my-state is-empty">남긴 대화가 없습니다.</p>
        )
      }
    </Loaded>
  );
}

function Consultations({
  storefront,
  onExpired,
}: {
  storefront: CustomerStorefront;
  onExpired: () => void;
}) {
  const load = useCallback(() => getConsultations(storefront), [storefront]);
  const [open, setOpen] = useState("");
  return (
    <Loaded load={load} onExpired={onExpired}>
      {(rows) =>
        rows.length ? (
          <ul className="my-list">
            {rows.map((row) => (
              <li key={row.session_id}>
                <button
                  type="button"
                  aria-expanded={open === row.session_id}
                  onClick={() => setOpen(open === row.session_id ? "" : row.session_id)}
                >
                  <time dateTime={row.created_at}>{when(row.created_at)}</time>
                  <span className="my-status" data-status={row.status}>
                    {STATUS[row.status] ?? row.status}
                  </span>
                  <span className="my-first">{row.first_message ?? "남긴 말이 없는 상담"}</span>
                </button>
                {open === row.session_id && (
                  <PastMessages
                    storefront={storefront}
                    sessionId={row.session_id}
                    onExpired={onExpired}
                  />
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="my-state is-empty">아직 상담 이력이 없습니다.</p>
        )
      }
    </Loaded>
  );
}

function Profile({
  storefront,
  onExpired,
}: {
  storefront: CustomerStorefront;
  onExpired: () => void;
}) {
  const load = useCallback(() => getCustomerProfile(storefront), [storefront]);
  return (
    <Loaded load={load} onExpired={onExpired}>
      {(profile) => (
        <div className="my-profile-card">
          <span className="my-avatar" aria-hidden="true">
            {profile.login_id.slice(0, 1).toUpperCase()}
          </span>
          <dl className="my-profile">
            <dt>아이디</dt>
            <dd>{profile.login_id}</dd>
            <dt>판매점</dt>
            <dd>{profile.company_name}</dd>
            <dt>가입일</dt>
            <dd>{new Date(profile.joined_at).toLocaleDateString("ko-KR")}</dd>
          </dl>
        </div>
      )}
    </Loaded>
  );
}

export function MyPage({
  storefront,
  onClose,
  onExpired,
}: {
  storefront: CustomerStorefront;
  onClose: () => void;
  onExpired: () => void;
}) {
  const [tab, setTab] = useState<(typeof TABS)[number]>(TABS[0]);
  return (
    <Modal title="마이페이지" onClose={onClose} className={`my-page ${TONE[tab]}`}>
      <div className="my-tabs" role="group" aria-label="마이페이지 보기">
        {TABS.map((name) => (
          <button key={name} type="button" aria-pressed={tab === name} onClick={() => setTab(name)}>
            {name}
          </button>
        ))}
      </div>
      {tab === "상담 이력" ? (
        <Consultations storefront={storefront} onExpired={onExpired} />
      ) : tab === "내 정보" ? (
        <Profile storefront={storefront} onExpired={onExpired} />
      ) : storefront === "interior" ? (
        <FurniturePurchaseList load={apiSource.purchases!} onExpired={onExpired} />
      ) : (
        <PurchaseList load={loadPcPurchases} onExpired={onExpired} />
      )}
    </Modal>
  );
}
