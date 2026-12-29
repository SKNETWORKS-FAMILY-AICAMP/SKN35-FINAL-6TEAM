// 처리 이력: 날짜별 게시판. 여기서는 결정하지 않는다. 지난 기록과 누락된 일을 찾아 담아서 센터장에게 보낸다.
import { now, nowMs } from "../clock";
import { Fragment, useState } from "react";
import type { PageProps } from "../AdminApp";
import { SuspensionState } from "../components/SuspensionState";
import { api } from "../api";
import { Steps } from "../components/ApprovalDetail";
import { Chip, Seg } from "../components/v2";
import {
  BASKET_MAX,
  dayOf,
  KIND_LABEL,
  nameOf,
  placeOf,
  readBasket,
  resultOf,
  saveBasket,
  sendToCenter,
  stateOf,
  type HistoryItem,
  type HistoryKind,
  type HistoryState,
} from "../history";
import { kstDay } from "../homeData";
import { ledger } from "../ledger";
import { readable, type RunDetail } from "../runData";
import { useData } from "../useData";
import { TicketModal } from "./IssuesPage";

type Period = "today" | "week" | "all";
const PAGE = 50;
const KINDS = Object.keys(KIND_LABEL) as HistoryKind[];

const clock = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});
const full = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul",
  month: "long",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});
const dayName = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul",
  month: "long",
  day: "numeric",
  weekday: "short",
});
const at = (iso: string) => full.format(new Date(iso));

function Detail({
  item,
  staff,
  go,
  tick,
  toast,
  onError,
  onTicket,
}: { item: HistoryItem; onTicket: (id: number) => void } & Pick<
  PageProps,
  "staff" | "go" | "tick" | "toast" | "onError"
>) {
  const { data: run } = useData<RunDetail | null>(
    () => (item.run_id ? api.get(`/api/admin/work/runs/${item.run_id}`) : Promise.resolve(null)),
    [item.run_id, tick],
    onError,
  );
  const place = item.kind === "agent" ? null : placeOf(item);
  return (
    <div className="hdetail">
      <dl className="info">
        <dt>들어온 때</dt>
        <dd>{at(item.created_at)}</dd>
        {!item.open && (
          <>
            <dt>처리한 때</dt>
            <dd>{item.decided_at ? at(item.decided_at) : "기록 없음"}</dd>
            <dt>처리한 사람</dt>
            <dd>{item.decided_by ?? "기록 없음"}</dd>
          </>
        )}
        {item.assignee_name && (
          <>
            <dt>담당자</dt>
            <dd>{item.assignee_name}</dd>
          </>
        )}
        {item.lines && item.lines.length > 0 && (
          <>
            <dt>발주 품목</dt>
            <dd>{item.lines.map((l) => `${l.name} ${l.quantity}개`).join(", ")}</dd>
          </>
        )}
        {item.matched_text && (
          <>
            <dt>감지한 말</dt>
            <dd>{item.matched_text}</dd>
          </>
        )}
        {item.note && (
          <>
            <dt>{item.kind === "hold" ? "멈춘 이유" : "남긴 말"}</dt>
            <dd>{readable(item.note)}</dd>
          </>
        )}
      </dl>
      {run && (
        <details>
          <summary>처리 과정 보기</summary>
          <Steps steps={run.steps} />
        </details>
      )}
      {item.kind === "agent" &&
        item.action === "TEMPORARY_SUSPENSION" &&
        item.status === "APPROVED" &&
        item.customer && (
          <SuspensionState
            customer={item.customer}
            isAdmin={staff.role === "ADMIN"}
            toast={toast}
            onError={onError}
          />
        )}
      {item.ticket_id && (
        <button type="button" className="act" onClick={() => onTicket(item.ticket_id!)}>
          이슈 기록 보기
        </button>
      )}
      {place && (
        <button type="button" className="act" onClick={() => go(place.page, place.query)}>
          {place.label}
        </button>
      )}
    </div>
  );
}

export function HistoryPage({ staff, tick, go, toast, onError, refresh }: PageProps) {
  const { data } = useData(ledger.history, [tick], onError);
  const today = kstDay(now());
  // 볼 기간. 빈 값은 그쪽 끝을 정하지 않은 것이고, 둘 다 비면 전체다
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState(today);
  const [state, setState] = useState<"all" | HistoryState>("all");
  const [kind, setKind] = useState<"all" | HistoryKind>("all");
  const [search, setSearch] = useState("");
  const [limit, setLimit] = useState(PAGE);
  // 주소(?key=po:3)로 들어오면 그 기록 하나만 펼쳐 보여 준다
  const [only, setOnly] = useState(() => new URLSearchParams(window.location.search).get("key"));
  const [opened, setOpened] = useState(only);
  const [picked, setPicked] = useState(readBasket);
  const [note, setNote] = useState("");
  const [ticket, setTicket] = useState<number | null>(null);

  if (!data) return <p className="v17 note">불러오는 중…</p>;

  const weekAgo = kstDay(new Date(nowMs() - 6 * 86400_000));
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  const RANGE: Record<Period, [string, string]> = {
    today: [today, today],
    week: [weekAgo, today],
    all: ["", ""],
  };
  const period = (Object.keys(RANGE) as Period[]).find(
    (p) => RANGE[p][0] === from && RANGE[p][1] === to,
  );
  const setPeriod = (p: Period) => {
    setFrom(RANGE[p][0]);
    setTo(RANGE[p][1]);
  };
  // 시작일이 종료일보다 늦어지면 다른 쪽을 같은 날로 맞춘다
  function pickRange(nextFrom: string, nextTo: string, moved: "from" | "to") {
    const wrong = nextFrom && nextTo && nextFrom > nextTo;
    setOnly(null);
    setFrom(wrong && moved === "to" ? nextTo : nextFrom);
    setTo(wrong && moved === "from" ? nextFrom : nextTo);
    setLimit(PAGE);
  }
  const inPeriod = data.filter((item) => {
    if (only) return item.key === only;
    const day = dayOf(item);
    if ((from || to) && !day) return false;
    if (day && ((from && day < from) || (to && day > to))) return false;
    if (!words.length) return true;
    const { who, problem } = nameOf(item);
    // 낱말을 여러 개 쓰면 모두 들어 있는 기록만 찾는다 (예: 황보나 이슈 완료)
    const text =
      `${who} ${problem} ${KIND_LABEL[item.kind]} ${resultOf(item, today).text} ${item.quote_id ? `견적 ${item.quote_id}번` : ""} ${item.decided_by ?? ""} ${item.note}`.toLowerCase();
    return words.every((word) => text.includes(word));
  });
  const byState = inPeriod.filter((i) => only || state === "all" || stateOf(i, today) === state);
  const rows = byState.filter((i) => only || kind === "all" || i.kind === kind);
  // 서버가 최신순으로 준다. 처리한 때를 모르는 기록은 맨 아래로 모은다
  const days = new Map<string, HistoryItem[]>();
  for (const item of [...rows.filter(dayOf), ...rows.filter((i) => !dayOf(i))].slice(0, limit)) {
    const day = dayOf(item) ?? "";
    days.set(day, [...(days.get(day) ?? []), item]);
  }
  const missed = data.filter((i) => stateOf(i, today) === "missed");
  const doneToday = data.filter((i) => !i.open && dayOf(i) === today);
  const waiting = data.filter((i) => stateOf(i, today) === "waiting");
  const basket = picked.flatMap((key) => data.filter((i) => i.key === key));

  function show(next: Period, nextState: typeof state) {
    setOnly(null);
    setPeriod(next);
    setState(nextState);
    setKind("all");
    setSearch("");
    setLimit(PAGE);
  }
  function keep(keys: string[]) {
    setPicked(keys);
    saveBasket(keys);
  }
  function toggle(key: string) {
    if (picked.includes(key)) return keep(picked.filter((k) => k !== key));
    if (basket.length >= BASKET_MAX)
      return toast(`한 번에 ${BASKET_MAX}건까지 담을 수 있습니다.`, "warn");
    keep([...basket.map((i) => i.key), key]);
  }
  function sendBasket() {
    const keys = basket.map((i) => i.key);
    saveBasket([]);
    sendToCenter(go, keys, note.trim());
  }

  const card = (
    label: string,
    count: number,
    hint: string,
    on: boolean,
    pick: () => void,
    tone = "",
  ) => (
    <button type="button" className={`box hcard ${tone}`} aria-pressed={on} onClick={pick}>
      <span>{label}</span>
      <b>{count}건</b>
      <small>{hint}</small>
    </button>
  );
  const at0 = (p: Period, s: typeof state) => !only && period === p && state === s;
  const empty = only
    ? "이 기록을 찾을 수 없습니다. 오래된 기록은 목록에서 빠졌을 수 있습니다."
    : period === "today" && state === "all" && kind === "all" && !words.length
      ? "오늘 처리한 기록이 아직 없습니다. 기간을 최근 7일로 넓히면 지난 기록이 나옵니다."
      : "이 조건에 맞는 기록이 없습니다. 기간을 넓히거나 종류를 전체로 바꿔 보세요.";

  return (
    <div className="v17 v2">
      <div id="view-history" className="view">
        <div className="title">
          <h1>처리 이력</h1>
          <span>
            지난 기록과 누락된 일을 찾아 센터장에게 보냅니다. 결정은 센터장 화면에서 합니다.
          </span>
        </div>

        <div className="hcards">
          {card("오늘 처리", doneToday.length, "오늘 끝낸 일", at0("today", "done"), () =>
            show("today", "done"),
          )}
          {card("처리 전", waiting.length, "오늘 들어와 기다리는 일", at0("today", "waiting"), () =>
            show("today", "waiting"),
          )}
          {card(
            "누락",
            missed.length,
            "어제까지 들어왔는데 처리하지 않은 일",
            at0("all", "missed"),
            () => show("all", "missed"),
            missed.length ? "bad" : "",
          )}
        </div>

        <section className="box" aria-label="기록 찾기">
          <div className="hfilter">
            <span className="flabel">기간</span>
            <Seg
              label="기간"
              value={only || !period ? ("" as Period) : period}
              onPick={(p) => {
                setOnly(null);
                setPeriod(p);
                setLimit(PAGE);
              }}
              options={[
                ["today", "오늘"],
                ["week", "최근 7일"],
                ["all", "전체"],
              ]}
            />
            <span className="hrange">
              <input
                type="date"
                aria-label="시작일"
                value={from}
                max={today}
                onChange={(e) => pickRange(e.target.value, to, "from")}
              />
              부터
              <input
                type="date"
                aria-label="종료일"
                value={to}
                max={today}
                onChange={(e) => pickRange(from, e.target.value, "to")}
              />
              까지
            </span>
            <span className="flabel">상태</span>
            <Seg
              label="상태"
              value={state}
              onPick={(s) => {
                setOnly(null);
                // 누락은 지난 날에 들어온 일이라 오늘만 보면 항상 비어 있다
                if (s === "missed" && period === "today") setPeriod("all");
                setState(s);
                setLimit(PAGE);
              }}
              options={[
                ["all", "전체"],
                ["done", "처리함"],
                ["missed", "누락"],
                ["waiting", "처리 전"],
              ]}
            />
            <input
              type="search"
              value={search}
              onChange={(e) => {
                setOnly(null);
                setSearch(e.target.value);
                setLimit(PAGE);
              }}
              placeholder="고객, 견적 번호, 내용 (예: 황보나 이슈)"
              aria-label="기록 찾기"
            />
          </div>
          <div className="bar" role="group" aria-label="종류">
            {(["all", ...KINDS] as const).map((k) => (
              <button
                key={k}
                type="button"
                aria-pressed={kind === k}
                onClick={() => {
                  setOnly(null);
                  setKind(k);
                  setLimit(PAGE);
                }}
              >
                {k === "all" ? "전체" : KIND_LABEL[k]}{" "}
                {k === "all" ? byState.length : byState.filter((i) => i.kind === k).length}
              </button>
            ))}
          </div>
          {only && (
            <p className="honly">
              고른 기록 하나만 보고 있습니다.{" "}
              <button type="button" className="textlink" onClick={() => show("today", "all")}>
                오늘 이력 보기 ›
              </button>
            </p>
          )}
          <div className="scroll">
            <table className="htable">
              <thead>
                <tr>
                  <th>담기</th>
                  <th>시각</th>
                  <th>종류</th>
                  <th>내용</th>
                  <th>결과</th>
                  <th>처리한 사람</th>
                  <th>
                    <span className="sr">보내기</span>
                  </th>
                </tr>
              </thead>
              {[...days].map(([day, items]) => (
                <tbody key={day}>
                  <tr className="hday">
                    <th colSpan={7} scope="rowgroup">
                      {day
                        ? dayName.format(new Date(`${day}T00:00:00+09:00`))
                        : "처리 시각 기록 없음"}
                      {day === today && " 오늘"}
                    </th>
                  </tr>
                  {items.map((item) => {
                    const { who, problem } = nameOf(item);
                    const result = resultOf(item, today);
                    const time = item.open ? item.created_at : item.decided_at;
                    const isOpen = opened === item.key;
                    return (
                      <Fragment key={item.key}>
                        <tr className={isOpen ? "cur" : undefined}>
                          <td>
                            <input
                              type="checkbox"
                              checked={picked.includes(item.key)}
                              onChange={() => toggle(item.key)}
                              aria-label={`${who}, ${problem} 담기`}
                            />
                          </td>
                          <td className="nw">
                            {time ? clock.format(new Date(time)) : "-"}
                            {item.open && <small>접수</small>}
                          </td>
                          <td className="nw">{KIND_LABEL[item.kind]}</td>
                          <td className="hwhat">
                            <button
                              type="button"
                              aria-expanded={isOpen}
                              onClick={() => setOpened(isOpen ? null : item.key)}
                            >
                              <b>{who}</b> {problem}
                            </button>
                          </td>
                          <td className="nw">
                            <Chip tone={result.tone}>{result.text}</Chip>
                          </td>
                          <td className="nw">
                            {item.open ? "-" : (item.decided_by ?? "기록 없음")}
                          </td>
                          <td className="nw">
                            <button
                              type="button"
                              className="act"
                              onClick={() => sendToCenter(go, [item.key])}
                            >
                              센터장에게 보내기
                            </button>
                          </td>
                        </tr>
                        {isOpen && (
                          <tr className="hopen">
                            <td colSpan={7}>
                              <Detail
                                staff={staff}
                                toast={toast}
                                item={item}
                                go={go}
                                tick={tick}
                                onError={onError}
                                onTicket={setTicket}
                              />
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })}
                </tbody>
              ))}
            </table>
          </div>
          {!rows.length && <p className="empty">{empty}</p>}
          {rows.length > limit && (
            <p className="hmore">
              <button type="button" className="act" onClick={() => setLimit(limit + PAGE)}>
                {Math.min(PAGE, rows.length - limit)}건 더 보기
              </button>
              <small>
                전체 {rows.length}건 가운데 {limit}건
              </small>
            </p>
          )}
        </section>

        {basket.length > 0 && (
          <section className="box hbasket" aria-label="담은 기록">
            <h2>담은 기록 {basket.length}건</h2>
            <ul>
              {basket.map((item) => {
                const { who, problem } = nameOf(item);
                return (
                  <li key={item.key}>
                    <span>
                      {who}, {problem}
                    </span>
                    <button
                      type="button"
                      onClick={() => toggle(item.key)}
                      aria-label={`${who}, ${problem} 빼기`}
                    >
                      ×
                    </button>
                  </li>
                );
              })}
            </ul>
            <div className="hsend">
              <input
                value={note}
                onChange={(e) => setNote(e.target.value)}
                maxLength={300}
                placeholder="센터장에게 요청할 말 (선택)"
                aria-label="센터장에게 요청할 말"
              />
              <button type="button" className="act" onClick={() => keep([])}>
                비우기
              </button>
              <button type="button" className="act go" onClick={sendBasket}>
                {basket.length}건 센터장에게 보내기
              </button>
            </div>
          </section>
        )}
      </div>
      {ticket && (
        <TicketModal
          id={ticket}
          staff={staff}
          onClose={() => setTicket(null)}
          onError={onError}
          toast={toast}
          onChanged={refresh}
        />
      )}
    </div>
  );
}
