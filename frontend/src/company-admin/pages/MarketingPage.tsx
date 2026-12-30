// 판매 분석 (2026-12-28 사용자 지시): 중점 관리·판매 상위·저회전·재고 부족 품목.
// 메뉴 이름은 '마케팅'이었으나 하는 일이 광고가 아니라 품목 관리라 바꿨다(12-28).
//
// 여기서 하는 일은 고객에게 밀기가 아니라 파는 쪽에서 손 쓰기다. 재고·발주 조절,
// 값 조절, 취급 목록 정리 셋 다 parts 표 값만 바꾸므로 고객 화면을 건드리지 않는다.
// 용어는 유통·MD 실무어를 쓴다 (R20 확장).
import { useState } from "react";
import type { PageProps } from "../AdminApp";
import { api } from "../api";
import { Chip, Seg } from "../components/v2";
import { AgentBar, More, type Topic } from "../components/AgentBar";
import { CATEGORY_LABEL, PART, won } from "../format";
import type { Merchandising, PartCard, SkewRow } from "../types";
import { useData } from "../useData";

type Group = "focus" | "best" | "idle" | "low";
const GROUPS: [Group, string][] = [
  ["focus", "중점 관리"],
  ["best", "판매 상위"],
  ["idle", "저회전"],
  ["low", "재고 부족"],
];

// 관리자가 고를 수 있는 조치. 셋 다 parts 표 값만 바꾼다.
const PLANS: [string, string][] = [
  ["stock_up", "재고 늘림"],
  ["stock_down", "재고 줄임"],
  ["price_down", "값 내림"],
  ["drop", "취급 중단"],
];
const PLAN_LABEL: Record<string, string> = Object.fromEntries(PLANS);

const shortWon = (n: number) =>
  n >= 100000000
    ? `${(n / 100000000).toFixed(1)}억`
    : n >= 10000
      ? `${Math.round(n / 10000).toLocaleString()}만`
      : `${Math.round(n).toLocaleString()}`;

function cat(key: string) {
  return CATEGORY_LABEL[key] ?? key;
}

/** 품목 카드 한 장. 사진·값·재고·판매가 한자리에 모인다. */
function Card({
  card,
  onFocus,
  onDrop,
}: {
  card: PartCard;
  onFocus: (c: PartCard, plan: string) => void;
  onDrop: (c: PartCard) => void;
}) {
  const [plan, setPlan] = useState("stock_up");
  // 잘 나가는데 재고가 없으면 가장 급한 일이다 (2026-12-28 자료에서 실제로 나옴).
  const urgent = card.sold > 0 && card.stock <= 0;
  return (
    <li className="mkcard">
      <div className="mkpic">
        {card.image_url ? (
          <img src={card.image_url} alt="" loading="lazy" />
        ) : (
          <span className="mknopic">사진 없음</span>
        )}
      </div>
      <div className="mkbody">
        <div className="mktop">
          <Chip tone="gray">{cat(card.category)}</Chip>
          {card.focus ? <Chip tone="green">중점 관리</Chip> : null}
          {urgent ? <Chip tone="red">품절</Chip> : null}
        </div>
        <b className="mkname">{card.name}</b>
        <small className="mkbrand">
          {card.brand}
          {card.model_number ? ` · ${card.model_number}` : ""}
        </small>
        <dl className="mkfacts">
          <div>
            <dt>판매가</dt>
            <dd>{won(card.price)}</dd>
          </div>
          <div>
            <dt>재고</dt>
            <dd className={urgent ? "bad" : ""}>{card.stock.toLocaleString()}개</dd>
          </div>
          <div>
            <dt>판매</dt>
            <dd>{card.sold.toLocaleString()}개</dd>
          </div>
          <div>
            <dt>재고액</dt>
            <dd>{shortWon(card.price * card.stock)}원</dd>
          </div>
        </dl>
        {card.focus ? (
          <div className="mkact">
            <span className="mkplan">{PLAN_LABEL[card.focus.plan] ?? "조치 미정"}</span>
            <small>{card.focus.added_by}</small>
            <button type="button" className="lnk" onClick={() => onDrop(card)}>
              중점 관리에서 빼기
            </button>
          </div>
        ) : (
          <div className="mkact">
            <select value={plan} onChange={(e) => setPlan(e.target.value)} aria-label="조치">
              {PLANS.map(([k, name]) => (
                <option value={k} key={k}>
                  {name}
                </option>
              ))}
            </select>
            <button type="button" className="act" onClick={() => onFocus(card, plan)}>
              중점 관리로
            </button>
          </div>
        )}
      </div>
    </li>
  );
}

/** 품목 편중. 가진 종류에 견줘 실제로 쓰인 종류가 얼마나 적은지 보인다. */
function SkewPanel({ rows }: { rows: SkewRow[] }) {
  const worst = rows.filter((r) => r.skewed);
  return (
    <section className="box mkside">
      <h2>품목 편중</h2>
      <p className="slsub">
        가진 품목에 견줘 실제 견적에 쓰인 종류가 몇인지 셉니다. 상위 두 종이 70%를 넘으면 편중으로
        봅니다.
      </p>
      <ul className="mkskew">
        {rows.map((r) => (
          <li key={r.category}>
            <div className="mkskewhead">
              <b>{cat(r.category)}</b>
              <span className={r.skewed ? "bad" : ""}>{Math.round(r.top2_share * 100)}%</span>
            </div>
            <div className="mkbar">
              <i style={{ width: `${Math.max(1, Math.round(r.top2_share * 100))}%` }} />
            </div>
            <small>
              {r.kinds.toLocaleString()}종 중 {r.used}종 사용 · 판매 {r.sold}개
            </small>
          </li>
        ))}
      </ul>
      {worst.length > 0 && (
        <p className="slwarn">
          <b>{worst.map((r) => cat(r.category)).join(" · ")}</b>에서 같은 품목만 반복해 뽑힙니다.
          수요가 없어서가 아니라 추천 후보에 들지 못해서입니다. 값을 조절하면 후보에 듭니다.
        </p>
      )}
    </section>
  );
}

// 요즘 어떤가를 보는 기간 (2026-12-28 사용자 지시: 기간에 따라 현황).
type Span = "7d" | "30d" | "90d" | "all";
const SPANS: [Span, string][] = [
  ["7d", "최근 7일"],
  ["30d", "최근 30일"],
  ["90d", "최근 90일"],
  ["all", "전체"],
];

export function MarketingPage({ tick, toast, onError }: PageProps) {
  const [group, setGroup] = useState<Group>("focus");
  const [span, setSpan] = useState<Span>("all");
  const [topic, setTopic] = useState<Topic | null>(null);
  const { data, setData } = useData<Merchandising>(
    () => api.get<Merchandising>(`/api/admin/merchandising?period=${span}`),
    [tick, span],
    onError,
  );

  async function onFocus(card: PartCard, plan: string) {
    try {
      setData(
        await api.post<Merchandising>(`/api/admin/merchandising/focus/${card.part_id}`, {
          reason: `${cat(card.category)} · 판매 ${card.sold}개 · 재고 ${card.stock}개`,
          plan,
        }),
      );
      toast("중점 관리로 넣었습니다.");
    } catch (e) {
      onError(e);
    }
  }
  async function onDrop(card: PartCard) {
    try {
      setData(await api.post<Merchandising>(`/api/admin/merchandising/focus/${card.part_id}/drop`));
      toast("중점 관리에서 뺐습니다.");
    } catch (e) {
      onError(e);
    }
  }

  const cards = data?.groups.find((g) => g.key === group)?.cards ?? [];
  const sums = data?.summary;

  return (
    <div className="v17 v2">
      <div className="cshead">
        <h1>판매 분석</h1>
        <Seg<Span> label="기간" value={span} onPick={setSpan} options={SPANS} />
      </div>
      {/* 기간을 고르면 기준이 달라진다. 숨기지 말고 적어 둔다 (2026-12-28). */}
      <p className="slsub mkspan">
        {span === "all"
          ? "판매 수량은 지금까지 쌓인 견적 전부를 셉니다. 기간을 고르면 그 기간에 구매가 확정된 것만 셉니다."
          : `${SPANS.find(([k]) => k === span)?.[1]} 동안 구매가 확정된 것만 셉니다. 중점 관리와 재고 부족은 지금 상태라 기간과 상관없습니다.`}
      </p>
      {!data || !sums ? (
        <p className="empty">불러오는 중…</p>
      ) : (
        <>
          {/* 지표 카드 한 줄 (2026-12-28 사용자가 보낸 화면 형식) */}
          <div className="slkpi mkkpi">
            {/* 용어는 유통·MD 실무어다 (2026-12-28 사용자 지시):
                잘 나가는 것은 고회전, 안 나가는 것은 저회전, 재고 부족은 결품,
                재고에 묶인 돈은 재고 자산이다. */}
            {[
              ["취급 품목", `${sums.kinds.toLocaleString()}종`, `등록된 ${PART} 전체`],
              [
                "고회전 품목",
                `${sums.used.toLocaleString()}종`,
                `취급의 ${((sums.used / Math.max(sums.kinds, 1)) * 100).toFixed(1)}%가 나감`,
              ],
              [
                "저회전 품목",
                `${sums.idle.toLocaleString()}종`,
                span === "all" ? "견적에 든 적 없음" : "이 기간에 안 나감",
              ],
              ["결품 임박", `${sums.low.toLocaleString()}종`, `재고 ${data.low_stock_line}개 이하`],
              ["재고 자산", `${shortWon(sums.tied_up)}원`, "판매가 × 재고 수량"],
            ].map(([title, value, hint]) => (
              <div key={title} className="box">
                <h3>{title}</h3>
                <b>{value}</b>
                <small>{hint}</small>
              </div>
            ))}
          </div>
          {/* 지금 손 쓸 일. 숫자만 보고 규칙으로 뽑으므로 AI 요금이 들지 않는다.
              '›' 를 누르면 바닥의 에이전트가 그 건을 풀어 준다 (2026-12-28). */}
          {data.advice.length > 0 && (
            <section className="box slbox mkadvice">
              <div className="slhead">
                <h2>지금 손 쓸 일</h2>
                <More
                  ask={setTopic}
                  label="지금 손 쓸 일"
                  question={`지금 눈에 띄는 것은 ${data.advice
                    .map((a) => a.title)
                    .join(", ")} 입니다. 무엇부터 해야 하는지 차례를 정해 주세요.`}
                />
              </div>
              <ul className="mkadvlist">
                {data.advice.map((a) => (
                  <li key={a.title} className={a.level}>
                    <span className="mkadvhead">
                      <Chip
                        tone={a.level === "danger" ? "red" : a.level === "warn" ? "amber" : "blue"}
                      >
                        {a.head}
                      </Chip>
                      <b>{a.title}</b>
                    </span>
                    <small>{a.detail}</small>
                    <More ask={setTopic} label={a.title} question={a.ask} />
                  </li>
                ))}
              </ul>
            </section>
          )}

          {/* 품목군마다 판매와 재고를 나란히 (2026-12-28 사용자 지시: 도표로 보기) */}
          <section className="box slbox">
            <div className="slhead">
              <h2>품목군별 판매와 재고</h2>
              <More
                ask={setTopic}
                label="품목군별 판매와 재고"
                question={`품목군별 판매·재고 자산은 ${data.by_category
                  .map(
                    (c) =>
                      `${cat(c.category)} 판매 ${c.sold}개(${won(c.revenue)})·재고 ${c.stock}개(재고 자산 ${won(c.stock_value)})`,
                  )
                  .join(
                    ", ",
                  )} 입니다. 어느 품목군의 재고를 줄이고 어디를 더 받아야 할지 설명해 주세요.`}
              />
            </div>
            <table className="sltable mkcat">
              <thead>
                <tr>
                  <th>품목군</th>
                  <th>판매</th>
                  <th>재고 자산</th>
                  <th className="r">재고</th>
                  <th className="r">결품</th>
                </tr>
              </thead>
              <tbody>
                {data.by_category.map((c) => {
                  const soldMax = Math.max(...data.by_category.map((x) => x.revenue), 1);
                  const stockMax = Math.max(...data.by_category.map((x) => x.stock_value), 1);
                  return (
                    <tr key={c.category}>
                      <td>{cat(c.category)}</td>
                      <td className="mkbarcell">
                        <i className="sell" style={{ width: `${(c.revenue / soldMax) * 100}%` }} />
                        <span>
                          {c.sold.toLocaleString()}개 · {shortWon(c.revenue)}
                        </span>
                      </td>
                      <td className="mkbarcell">
                        <i
                          className="hold"
                          style={{ width: `${(c.stock_value / stockMax) * 100}%` }}
                        />
                        <span>{shortWon(c.stock_value)}</span>
                      </td>
                      <td className="r">{c.stock.toLocaleString()}개</td>
                      <td className="r">
                        {c.short > 0 ? <Chip tone="amber">{c.short}종</Chip> : "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <p className="slsub">
              파란 막대는 판매 금액, 주황 막대는 재고 자산입니다. 주황이 길고 파랑이 짧은 품목군에
              돈이 오래 묶여 있습니다.
            </p>
          </section>

          <div className="mkwrap">
            <section className="box slbox">
              <div className="slhead">
                <h2>품목 관리</h2>
                <Seg<Group>
                  label="갈래"
                  value={group}
                  onPick={setGroup}
                  options={GROUPS.map(([k, name]) => {
                    const n = data.groups.find((g) => g.key === k)?.cards.length ?? 0;
                    return [k, `${name} ${n}`] as [Group, string];
                  })}
                />
              </div>
              {cards.length ? (
                <ul className="mkcards">
                  {cards.map((c) => (
                    <Card key={c.part_id} card={c} onFocus={onFocus} onDrop={onDrop} />
                  ))}
                </ul>
              ) : (
                <p className="slsub">
                  {group === "focus"
                    ? "중점 관리로 정한 품목이 없습니다. 다른 갈래에서 골라 넣으세요."
                    : "해당하는 품목이 없습니다."}
                </p>
              )}
            </section>
            <SkewPanel rows={data.skew} />
          </div>
        </>
      )}
      {/* 에이전트 띠는 화면 바닥에 (2026-12-28 사용자 지시) */}
      <div className="slchatwrap">
        <AgentBar
          title="판매 분석 에이전트"
          path="/api/admin/merchandising"
          period={span}
          intro="재고와 상품 구성을 함께 보고 있습니다. 어느 품목을 더 받고 어느 재고를 줄일지 물어보세요. 위 '지금 손 쓸 일'의 › 를 누르면 그 건만 풀어 드립니다. 매입가·납기 자료는 없습니다."
          hints={(t) =>
            t
              ? [`${t.label}, 무엇부터 하면 되나요?`, `${t.label}을(를) 두면 어떤 손해가 있나요?`]
              : [
                  "지금 발주가 급한 품목은 어디인가요?",
                  "재고를 줄여야 할 품목군은 어디인가요?",
                  "잘 나가는 품목과 안 나가는 품목의 차이는 무엇인가요?",
                ]
          }
          onError={onError}
          toast={toast}
          tick={tick}
          topic={topic}
          onClearTopic={() => setTopic(null)}
        />
      </div>
    </div>
  );
}
