/**
 * 가구 상담 한 화면. 왼쪽에서 정하고 오른쪽 방에서 바로 확인한다.
 * 조건·배치·금액은 이 화면이 계산하고, 상품과 상담 자료만 source 에서 받는다.
 */
import {
  useCallback,
  useDeferredValue,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
} from "react";
import type { ChatMessage } from "../../api/client";
import {
  ConsultControls,
  useConsultControls,
  acceptRecommendation,
  commandText,
  nextStep,
} from "../chat/screenCommands";
import { ChatPanel } from "../chat/ChatPanel";
import type { ChatState } from "../chat/chatState";
import { ConsultDock } from "../consult-shell/ConsultDock";
import { CompleteConsultation } from "../customer/CompleteConsultation";
import { OfficeBoard } from "../office/OfficeBoard";
import { teamNotesForOffice } from "../office/officeNotes";
import type { OfficeState } from "../office/officeState";
import { deskOf, inspect, seatedSet, serverPlan, type Verdict } from "./arrange";
import { clearestCorner } from "./camera";
import { measureFit } from "./candidates";
import { SourceError, type Answer, type InteriorSource, type SourceNote } from "./data/source";
import { parseNeeds, type PreviousTurn } from "./parseNeeds";
import { GREETING, heard, restoreSurvey, screenContext, settle } from "./reply";
import { RoomModel, type RoomView } from "./RoomModel";
import {
  canOpen,
  countOf,
  initialState,
  judge,
  loadDraft,
  newId,
  place,
  productPlacement,
  quoteOf,
  recommendedQuote,
  reducer,
  saveDraft,
  STEP_LABELS,
  STEPS,
  type ConsultState,
  type ConsultAction,
} from "./state";
import { seriesName, typeText } from "./productText";
import { PickStep, ProductPhoto, type Shelf } from "./steps/PickStep";
import { PlaceStep } from "./steps/PlaceStep";
import { QuoteStep } from "./steps/QuoteStep";
import { RoomStep } from "./steps/RoomStep";
import { cm, ROLE_LABELS, won, type Product, type Role } from "./types";
import { useInteriorOffice } from "./useInteriorOffice";
import "../pc-consult/consultationLayout.css";
import "./interiorConsult.css";
import "./stepStage.css";

type Loaded = { products: Product[] } | { error: string };

const now = () => new Date().toISOString();

function message(
  id: number,
  sessionId: string,
  role: ChatMessage["role"],
  content: string,
  sources?: SourceNote[],
): ChatMessage {
  return {
    id,
    session_id: sessionId,
    role,
    content,
    created_at: now(),
    quick_replies: [],
    nlu: null,
    ...(sources?.length ? { sources: sources.map(({ title, url }) => ({ title, url })) } : {}),
  };
}

/** 글과 말로 들어온 요청. 조건이면 칸에 옮기고, 아니면 화면 값이나 상담 자료로 답한다. */
function useInteriorChat(
  source: InteriorSource,
  sessionId: string,
  stateRef: { current: ConsultState },
  apply: (text: string, previous?: PreviousTurn) => string | null,
  suggested: Product[],
  dispatch: React.Dispatch<ConsultAction>,
  onExpired: () => void,
  controls: ReturnType<typeof useConsultControls>["active"],
) {
  const [chat, setChat] = useState<ChatState>(() => ({
    messages: [message(1, sessionId, "assistant", GREETING[source.kind])],
    pending: null,
    error: null,
  }));
  const [formNotice, setFormNotice] = useState("");
  const memory = useRef<Answer["memory"] | null>(null);
  const [ready, setReady] = useState(!source.transcript);
  const [reload, setReload] = useState(0);
  const retryTurn = useRef<{ text: string; id: string; noted: string | null } | null>(null);
  const sending = useRef(false);
  useEffect(() => {
    let active = true;
    setFormNotice("");
    memory.current = null;
    retryTurn.current = null;
    const greeting = message(0, sessionId, "assistant", GREETING[source.kind]);
    setChat({ messages: [greeting], pending: null, error: null });
    setReady(!source.transcript);
    if (source.transcript) {
      source
        .transcript(sessionId)
        .then((data) => {
          if (!active) return;
          memory.current = data.memory ?? null;
          if (
            stateRef.current.sessionId === sessionId &&
            stateRef.current.recommendedSources === null
          ) {
            const restored = restoreSurvey(stateRef.current, data);
            stateRef.current = restored;
            dispatch({ type: "RESTORE", state: restored });
          }
          setChat({
            messages: [
              greeting,
              ...data.messages.map((row) => ({
                ...message(row.id, sessionId, row.role, row.content, row.sources),
                created_at: row.created_at,
              })),
            ],
            pending: null,
            error: null,
          });
          setReady(true);
        })
        .catch((error: unknown) => {
          if (!active) return;
          if (error instanceof SourceError && error.status === 401) return onExpired();
          setChat((current) => ({ ...current, error: "상담 기록을 불러올 수 없습니다." }));
        });
    }
    return () => {
      active = false;
    };
  }, [source, sessionId, onExpired, reload, stateRef, dispatch]);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const send = useCallback(
    async (raw: string) => {
      const text = raw.trim();
      if (!text || !ready || sending.current) return;
      const add = (content?: string, sources?: SourceNote[]) =>
        setChat((current) => {
          const id = (current.messages.at(-1)?.id ?? 0) + 1;
          return {
            messages: [
              ...current.messages,
              message(id, sessionId, "user", text),
              ...(content ? [message(id + 1, sessionId, "assistant", content, sources)] : []),
            ],
            pending: null,
            error: null,
          };
        });
      const [user, assistant] = chat.messages.slice(-2);
      const previousTurn =
        user?.role === "user" && assistant?.role === "assistant"
          ? { question: user.content, reply: assistant.content }
          : undefined;
      const accept = acceptRecommendation.test(commandText(text));
      // 실패한 요청도 이미 화면에 반영됐으므로 재전송할 때 예산을 다시 증감하지 않는다.
      const retry = retryTurn.current?.text === text ? retryTurn.current : null;
      const noted = retry ? retry.noted : accept ? null : apply(text, previousTurn);
      const current = stateRef.current;
      if (
        accept &&
        (!source.ask ||
          !current.measured ||
          !current.budget ||
          !current.buy.length ||
          current.confirmedAt)
      ) {
        const reason = !source.ask
          ? "근거를 확인한 추천은 판매점에 로그인한 상담에서 이용할 수 있어요."
          : current.confirmedAt
            ? "이미 저장한 견적입니다."
            : "방 크기와 살 가구, 전체 예산을 먼저 알려 주세요.";
        add(reason);
        return;
      }
      if (!source.ask) {
        setFormNotice(
          noted ?? "예시 화면에 메모했습니다. AI 상담은 판매점에 로그인하면 이용할 수 있어요.",
        );
        add();
        return;
      }
      sending.current = true;
      setFormNotice(noted ?? "");
      retryTurn.current = retry ?? { text, id: newId(), noted };
      setChat((current) => ({ ...current, pending: text, error: null }));
      try {
        const state = stateRef.current;
        const scope = controls.current?.scope;
        const interpret =
          !accept &&
          !noted &&
          (state.step === "pick" || state.step === "place") &&
          state.measured &&
          !!state.budget &&
          state.buy.length > 0 &&
          !state.confirmedAt;
        const answer = await source.ask({
          question: text,
          sessionId,
          turnId: retryTurn.current.id,
          memory: memory.current,
          plan: state.measured ? serverPlan(state.room, state.items, judge(state)) : null,
          screenNote: JSON.stringify(
            accept ||
              interpret ||
              ((noted || /추천|골라|고르자|수납|인용/.test(text)) &&
                !/최저가|가장 싼|얼마|왜|배송|설치/.test(text))
              ? {
                  ...(interpret
                    ? screenContext(state, suggested)
                    : {
                        step: state.step,
                        room_mm: state.measured ? [state.room.width, state.room.depth] : null,
                        budget_krw: state.budget,
                        wanted: state.buy,
                        owned_mm: state.own,
                      }),
                  ceiling_mm: state.room.height,
                  recommendation: accept ? "quote" : interpret ? "interpret" : "preview",
                  ...(interpret && {
                    offered_skus: Object.fromEntries(suggested.map((p) => [p.role, p.sku])),
                  }),
                  selected_skus: Object.fromEntries(
                    [...(accept ? suggested : []), ...Object.values(state.picks)].map((p) => [
                      p.role,
                      p.sku,
                    ]),
                  ),
                }
              : screenContext(state, suggested),
          ),
        });
        if (!alive.current || stateRef.current.sessionId !== sessionId) return;
        if (
          (accept || (interpret && answer.action === "apply_recommended_build")) &&
          answer.kind === "quote" &&
          answer.sources.length
        ) {
          const shelves = await Promise.all(state.buy.map((role) => source.products(role)));
          if (!alive.current || stateRef.current.sessionId !== sessionId) return;
          memory.current = answer.memory;
          retryTurn.current = null;
          if (
            stateRef.current !== state ||
            (interpret && controls.current?.scope !== scope) ||
            document.querySelector("dialog[open]:modal")
          ) {
            add("조건이 바뀌었습니다. 현재 조건으로 다시 추천을 요청해 주세요.");
            return;
          }
          const next = recommendedQuote(state, shelves, answer.sources, suggested);
          if (typeof next === "string") {
            add(next);
            return;
          }
          stateRef.current = next;
          dispatch({ type: "RESTORE", state: next });
          add("추천 구성의 가격과 배치를 확인하고 견적을 열었습니다.", answer.sources);
          return;
        }
        dispatch({ type: "ANSWER", answer, previous: memory.current, sent: state });
        memory.current = answer.memory;
        retryTurn.current = null;
        add(answer.text, answer.sources);
      } catch (error) {
        if (!alive.current || stateRef.current.sessionId !== sessionId) return;
        if (error instanceof SourceError && error.status === 401) return onExpired();
        setChat((current) => ({
          ...current,
          pending: null,
          error:
            error instanceof SourceError
              ? error.message
              : "대화를 저장하지 못했습니다. 다시 보내 주세요.",
        }));
      } finally {
        sending.current = false;
      }
    },
    [
      apply,
      chat.messages,
      controls,
      dispatch,
      onExpired,
      sessionId,
      source,
      stateRef,
      ready,
      suggested,
    ],
  );
  return { chat, send, ready, formNotice, retry: () => setReload((value) => value + 1) };
}

export function InteriorConsult({
  source,
  companyName,
  owner,
  onOffice,
  onExpired,
}: {
  source: InteriorSource;
  companyName: string;
  /** 새로고침 뒤 이어 볼 때 같은 사람인지 가리는 값 */
  owner: string;
  onOffice?: (office: OfficeState) => void;
  onExpired: () => void;
}) {
  const [state, dispatch] = useReducer(reducer, owner, (key) => loadDraft(key) ?? initialState());
  const controls = useConsultControls(state.sessionId);
  const [view, setView] = useState<RoomView>("solid");
  const [corner, setCorner] = useState(0);
  const [side, setSide] = useState<"room" | "office">("room");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  // 돌림 손잡이는 어느 단계에서나 늘 한 가구 앞에 있다. 고른 가구가 없으면 첫 가구에 둔다.
  // 책상 짝 의자는 책상을 따라 움직이니 책상을 고른 것으로 본다.
  const activeId = useMemo(() => {
    const sitting = seatedSet(state.items);
    const picked = state.items.find((item) => item.id === selectedId);
    if (picked && sitting.has(picked)) return deskOf(state.items, picked)?.id ?? picked.id;
    if (picked) return picked.id;
    return (state.items.find((item) => !sitting.has(item)) ?? state.items[0])?.id ?? null;
  }, [state.items, selectedId]);
  const [routeId, setRouteId] = useState<string | null>(null);
  const [peek, setPeek] = useState<Product | null>(null);
  const [tab, setTab] = useState<Role | null>(null);
  const [loaded, setLoaded] = useState<Partial<Record<Role, Loaded>>>({});
  const [attempt, setAttempt] = useState(0);
  const work = useRef<HTMLDivElement>(null);
  const stateRef = useRef(state);
  stateRef.current = state;
  const { office, start, report, wait, finish } = useInteriorOffice(owner);
  const notes = useMemo(() => teamNotesForOffice(office), [office]);
  useEffect(() => onOffice?.(office), [office, onOffice]);
  useEffect(() => saveDraft(owner, state), [owner, state]);

  // 끌고 있는 동안에는 그림부터 따라오고 길 계산은 뒤따른다.
  const settled = useDeferredValue(state);
  const verdict: Verdict = useMemo(
    () => inspect(settled.room, settled.items, settled.rules),
    [settled.room, settled.items, settled.rules],
  );

  /* ── 상품 ── */
  const role =
    tab && state.buy.includes(tab)
      ? tab
      : (state.buy.find((item) => !state.picks[item]) ?? state.buy[0] ?? null);
  const shelf = role ? loaded[role] : undefined;
  const loadRoles = state.buy
    .filter((r) => state.recommendedSources?.length || (state.step === "pick" && r === role))
    .join(",");
  useEffect(() => {
    const controller = new AbortController();
    for (const role of loadRoles.split(",").filter(Boolean) as Role[]) {
      if (loaded[role]) continue;
      source
        .products(role, controller.signal)
        .then((products) => {
          if (!controller.signal.aborted)
            setLoaded((current) => ({ ...current, [role]: { products } }));
        })
        .catch((error: unknown) => {
          if (controller.signal.aborted) return;
          if (error instanceof SourceError && error.status === 401) return onExpired();
          setLoaded((current) => ({
            ...current,
            [role]: {
              error:
                error instanceof SourceError
                  ? error.message
                  : "판매점 서버에 닿지 않습니다. 인터넷 연결을 확인하고 다시 불러와 주세요.",
            },
          }));
        });
    }
    return () => controller.abort();
    // 실패한 목록은 '다시 불러오기'를 눌렀을 때만 다시 읽는다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadRoles, source, attempt, state.sessionId]);
  const { room, rules, items } = settled;
  const picking = state.step === "pick";
  const candidates = useMemo(
    () =>
      picking && shelf && "products" in shelf
        ? measureFit({ ...settled, room, rules, items }, shelf.products)
        : null,
    // 가격·예산이 바뀌어도 들어가는지는 그대로다. 배치를 옮기는 동안에는 재지 않는다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [picking, shelf, room, rules, items],
  );
  const shelfView: Shelf = candidates
    ? { status: "ready", candidates }
    : shelf && "error" in shelf
      ? { status: "failed", message: shelf.error }
      : { status: "loading" };

  /* ── 실제로 한 계산을 팀 기록으로 ── */
  const conditions = `방 ${cm(state.room.width)} × ${cm(state.room.depth)}cm, ${
    state.buy.map((item) => ROLE_LABELS[item]).join(", ") || "살 가구 없음"
  }${state.budget ? `, 예산 ${won(state.budget)}` : ""}`;
  const reported = useRef({ conditions: "", shelf: "", layout: "", quote: "" });
  useEffect(() => {
    if (state.step === "room" || reported.current.conditions === conditions) return;
    reported.current = { conditions, shelf: "", layout: "", quote: "" };
    start(`${conditions} 조건으로 시작합니다.`);
  }, [state.step, conditions, start]);
  useEffect(() => {
    if (state.step !== "pick" || !role || !candidates) return;
    const fitting = candidates.filter((item) => item.fit === "fits").length;
    const text = `${ROLE_LABELS[role]} ${candidates.length}개 가운데 ${fitting}개가 방에 들어갑니다. 크기 계산`;
    if (reported.current.shelf === text) return;
    reported.current.shelf = text;
    report("design", fitting ? "done" : "ask", text);
  }, [state.step, role, candidates, report]);
  useEffect(() => {
    if (state.step === "room" || !settled.items.length) return;
    const text = verdict.blocked
      ? `걸리는 곳 ${verdict.issues.length}군데. ${verdict.issues[0].text}`
      : `가구 ${settled.items.length}개를 놓아 걸리는 곳이 없습니다. 배치 규칙 계산`;
    const timer = setTimeout(() => {
      if (reported.current.layout === text) return;
      reported.current.layout = text;
      report("validation", verdict.blocked ? "fix" : "done", text);
    }, 500);
    return () => clearTimeout(timer);
  }, [state.step, settled.items, verdict, report]);
  // 확인한 뒤 무엇이든 바꾸면 위쪽 띠의 "견적 확정"도 풀린다.
  const confirmed = useRef(state.confirmedAt);
  useEffect(() => {
    if (confirmed.current && !state.confirmedAt) {
      reported.current = { ...reported.current, layout: "", quote: "" };
      wait("확인한 뒤 구성이 바뀌었습니다. 견적을 다시 확인해 주세요.");
    }
    confirmed.current = state.confirmedAt;
  }, [state.confirmedAt, wait]);
  const total = quoteOf(state).total;
  useEffect(() => {
    if (state.step !== "quote") return;
    const text = `가구 ${Object.keys(state.picks).length}개 ${won(total)}`;
    if (reported.current.quote === text) return;
    reported.current.quote = text;
    report("quotation", "done", text);
    wait("배송비와 설치비는 따로입니다. 견적을 보고 확인해 주세요.");
  }, [state.step, state.picks, total, report, wait]);

  /* ── 대화 ── */
  const apply = useCallback((text: string, previous?: PreviousTurn) => {
    const before = stateRef.current;
    const { needs, notes } = settle(
      parseNeeds(text, before.measured, previous, before.own),
      before,
    );
    const noted = heard(needs);
    let current = noted ? reducer(before, { type: "NEEDS", needs }) : before;
    if (
      current.step === "room" &&
      (noted ||
        nextStep.test(commandText(text)) ||
        /^(?:가구 고르기|배치 보기)$/.test(commandText(text)))
    ) {
      const step = current.buy.length ? "pick" : "place";
      if (canOpen(current, step)) {
        current = reducer(current, { type: "GO", step });
      }
    }
    if (current !== before) {
      stateRef.current = current;
      dispatch({ type: "RESTORE", state: current });
    }
    return [noted, ...notes].filter(Boolean).join(" ") || null;
  }, []);
  /* ── 방에 비춰 볼 후보 ── */
  const suggested = useMemo(
    () =>
      state.buy.flatMap((role) => {
        const list = loaded[role];
        if (!list || !("products" in list) || state.picks[role]) return [];
        const matches = list.products.filter((p) =>
          state.recommendedSources?.some((ref) =>
            ref.url ? ref.url === p.source_url : ref.title === p.name,
          ),
        );
        return matches.length === 1 ? matches : [];
      }),
    [loaded, state.buy, state.picks, state.recommendedSources],
  );
  const { chat, send, ready, formNotice, retry } = useInteriorChat(
    source,
    state.sessionId,
    stateRef,
    apply,
    suggested,
    dispatch,
    onExpired,
    controls.active,
  );
  const preview = useMemo(() => {
    if (!state.measured || (state.step !== "room" && state.step !== "pick")) return state;
    let draft = state;
    for (const product of suggested) {
      const item = productPlacement(product);
      if (item) draft = { ...draft, items: place(draft, { ...item, label: `추천 ${item.label}` }) };
    }
    return draft;
  }, [state, suggested]);
  const showingPreview = preview !== state;
  const failedOffers = state.recommendedSources?.length
    ? state.buy.filter((r) => !state.picks[r] && loaded[r] && "error" in loaded[r])
    : [];
  const previewVerdict = useMemo(
    () => (showingPreview ? judge(preview) : verdict),
    [preview, showingPreview, verdict],
  );

  /* ── 방 그림 구석에 띄울 고른 가구의 상품 사진. 모형과 실물을 바로 견줘 본다 ── */
  const shown = useMemo(() => {
    if (state.step === "pick") return null;
    const item = state.items.find((other) => other.id === activeId);
    const product = item && state.picks[item.role];
    return item && product && product.sku === item.sku ? { item, product } : null;
  }, [state.step, state.items, state.picks, activeId]);
  const ghost = useMemo(() => {
    if (!peek || state.step !== "pick" || state.picks[peek.role]?.sku === peek.sku) return null;
    const item = productPlacement(peek);
    if (!item) return null;
    const found = place(preview, item).find((other) => other.id === item.id);
    return found ? { ...found, id: "ghost" } : null;
  }, [peek, state, preview]);

  // 가구를 새로 들일 때만 시점을 옮긴다. 고객이 직접 돌렸거나 끌어 옮기는 동안에는 그대로 둔다.
  const turnedByHand = useRef(false);
  const lineup = state.items.map((item) => `${item.id}:${item.sku}`).join();
  useEffect(() => {
    if (!turnedByHand.current)
      setCorner((value) => clearestCorner(stateRef.current.room, stateRef.current.items, value));
  }, [lineup, state.beforeAuto]);

  const step = state.step;
  const firstStep = useRef(step);
  useEffect(() => {
    if (firstStep.current === step) return;
    firstStep.current = step;
    setPeek(null);
    setRouteId(null);
    // 단계가 바뀌면 새 제목부터 읽게 한다. 이미 보이는 자리면 화면을 움직이지 않는다.
    // 넓은 화면에서는 단계 칸 안에서 스크롤하니 새 단계는 맨 위에서 시작한다.
    if (work.current) work.current.scrollTop = 0;
    const heading = work.current?.querySelector<HTMLElement>("h1");
    heading?.focus({ preventScroll: true });
    if (work.current && work.current.getBoundingClientRect().top < 0)
      work.current.scrollIntoView({ block: "start" });
  }, [step]);

  // 가구를 끄는 동안 대화 칸까지 다시 그리지 않는다.
  const chatPanel = useMemo(
    () => (
      <ChatPanel
        key={state.sessionId}
        live={source.kind === "live"}
        state={chat}
        disabled={!ready}
        onSend={send}
        notes={notes}
        officeRunStatus={office.runStatus}
        compactWelcome={chat.messages.length < 2}
        inputPlaceholder="예: 방 300×400, 침대랑 책상 80만 원 안에서"
        keepChildren
      >
        {formNotice && <p role="status">{formNotice}</p>}
      </ChatPanel>
    ),
    [state.sessionId, source.kind, chat, send, notes, office.runStatus, ready, formNotice],
  );
  const status = !state.measured
    ? "예시 크기 방입니다. 방 크기를 적어 주세요."
    : !state.items.length
      ? `${cm(state.room.width)} × ${cm(state.room.depth)}cm 빈 방`
      : verdict.blocked
        ? verdict.issues[0].text
        : "걸리는 곳이 없습니다.";

  const restart = () => {
    dispatch({ type: "RESET" });
    setSelectedId(null);
    setLoaded({});
    setTab(null);
  };
  const complete = async () => {
    try {
      await source.complete?.(state.sessionId);
    } catch (cause) {
      if (cause instanceof SourceError && cause.status === 401) onExpired();
      throw cause;
    }
  };

  return (
    <ConsultControls.Provider value={controls}>
      <div className="layout integrated-workspace ic-layout consult-fill" data-step={step}>
        <div className="consultation-topline">
          <div>
            <span className="consultation-company-mark" aria-hidden="true">
              B
            </span>
            <span>
              <strong>{companyName}</strong>의 가구 상담실
            </span>
          </div>
          {source.complete && <CompleteConsultation complete={complete} onRestart={restart} />}
          <span className="consultation-presence">
            <i aria-hidden="true" /> 배치와 금액은 규칙으로 계산합니다
          </span>
        </div>

        <section
          className="ic-work pc-app pc-embedded"
          id="results"
          ref={work}
          aria-label="가구 상담"
        >
          <nav className="ic-journey" aria-label="상담 단계">
            <ol>
              {STEPS.map((item, index) => (
                <li key={item}>
                  <button
                    type="button"
                    aria-current={item === step ? "step" : undefined}
                    disabled={!canOpen(state, item)}
                    onClick={() => dispatch({ type: "GO", step: item })}
                  >
                    <span>{index + 1}</span>
                    {STEP_LABELS[item]}
                  </button>
                </li>
              ))}
            </ol>
          </nav>
          {(step === "pick" || step === "place") && Object.keys(state.picks).length > 0 && (
            <p className="ic-hint" role="status">
              선택한 가구 ·{" "}
              {Object.values(state.picks)
                .map((product) => {
                  const count = countOf(state, product.role);
                  return count > 1 ? `${product.name} × ${count}` : product.name;
                })
                .join(", ")}{" "}
              · {won(total)}
            </p>
          )}
          {step === "room" && <RoomStep state={state} dispatch={dispatch} />}
          {step === "pick" && role && (
            <PickStep
              state={state}
              dispatch={dispatch}
              role={role}
              suggested={suggested}
              onRole={(next) => {
                setTab(next);
                setPeek(null);
              }}
              shelf={shelfView}
              onPick={(product) => {
                setTab(product.role);
                setPeek(null);
                dispatch({ type: "PICK", product });
                setSelectedId(product.role);
              }}
              onPeek={setPeek}
              onRetry={() => {
                setLoaded((current) => ({ ...current, [role]: undefined }));
                setAttempt((value) => value + 1);
              }}
            />
          )}
          {step === "pick" && !role && (
            <div className="pc-empty">
              <h2>살 가구가 없습니다</h2>
              <button
                type="button"
                className="pc-button pc-secondary"
                onClick={() => dispatch({ type: "GO", step: "room" })}
              >
                살 가구 정하기
              </button>
            </div>
          )}
          {step === "place" && (
            <PlaceStep
              state={state}
              dispatch={dispatch}
              verdict={verdict}
              selectedId={activeId}
              onSelect={setSelectedId}
              onRoute={setRouteId}
            />
          )}
          {step === "quote" && (
            <QuoteStep
              state={state}
              dispatch={dispatch}
              verdict={verdict}
              companyName={companyName}
              example={source.kind === "example"}
              confirm={source.confirm}
              purchase={source.purchase}
              onExpired={onExpired}
              onRefresh={() => {
                setLoaded({});
                dispatch({ type: "GO", step: "pick" });
              }}
              onHome={restart}
              onConfirm={(quoteId) => {
                if (stateRef.current !== state) return false;
                dispatch({ type: "CONFIRM", at: now(), quoteId });
                finish(`합계 ${won(total)} 구성을 고객이 확인했습니다.`);
                return true;
              }}
            />
          )}
        </section>

        <div className="ic-side">
          <section className="ic-room" id="workspace" aria-label="방 모형과 AI 팀 사무실">
            <header>
              <div className="ic-switch" role="group" aria-label="오른쪽 화면">
                <button
                  type="button"
                  aria-pressed={side === "room"}
                  onClick={() => setSide("room")}
                >
                  내 방
                </button>
                <button
                  type="button"
                  aria-pressed={side === "office"}
                  onClick={() => setSide("office")}
                >
                  AI 팀 사무실
                </button>
              </div>
              {side === "room" && (
                <div className="ic-view">
                  <button
                    type="button"
                    aria-pressed={view === "plan"}
                    onClick={() => setView(view === "plan" ? "solid" : "plan")}
                  >
                    {view === "plan" ? "입체로 보기" : "위에서 보기"}
                  </button>
                  <button
                    type="button"
                    disabled={view === "plan"}
                    onClick={() => {
                      turnedByHand.current = true;
                      setCorner((value) => value + 1);
                    }}
                  >
                    시점 돌리기
                  </button>
                </div>
              )}
            </header>
            {side === "room" ? (
              <>
                <div className="ic-stage" data-example={state.measured ? undefined : ""}>
                  <RoomModel
                    room={state.room}
                    items={preview.items}
                    verdict={previewVerdict}
                    view={view}
                    corner={corner}
                    selectedId={activeId}
                    routeId={routeId}
                    ghost={ghost}
                    onSelect={setSelectedId}
                    onMove={showingPreview ? undefined : (item) => dispatch({ type: "MOVE", item })}
                    onOpening={(id, change) => dispatch({ type: "OPENING", id, change })}
                    label={`가로 ${cm(state.room.width)}cm 세로 ${cm(state.room.depth)}cm 방, 가구 ${preview.items.length}개${showingPreview ? ", 추천 배치 미리보기" : ""}`}
                  />
                  {shown && !ghost && (
                    <figure className="ic-photo-card" data-testid="photo-card">
                      <ProductPhoto product={shown.product} compact />
                      <figcaption>
                        <strong>{shown.item.label}</strong>
                        <span>
                          {seriesName(shown.product)} {typeText(shown.product)}
                        </span>
                        <small>상품 사진</small>
                      </figcaption>
                    </figure>
                  )}
                </div>
                <p
                  className="ic-status"
                  role="status"
                  data-testid="room-status"
                  data-blocked={state.measured && previewVerdict.blocked ? "" : undefined}
                >
                  {showingPreview
                    ? `추천 배치 미리보기 · ${previewVerdict.blocked ? previewVerdict.issues[0].text : "걸리는 곳이 없습니다."}`
                    : status}
                </p>
                {suggested.length > 0 && (state.step === "room" || state.step === "pick") && (
                  <section className="pc-section" aria-label="상담 추천 가구">
                    <h3>상담 추천 가구</h3>
                    {suggested.map((p) => (
                      <p key={p.sku}>
                        {p.name} · {won(p.price)}{" "}
                        {state.measured && productPlacement(p) && p.stock !== 0 ? (
                          <button
                            type="button"
                            className="pc-button pc-secondary"
                            aria-label={`${p.name} 선택`}
                            onClick={() => dispatch({ type: "PICK", product: p })}
                          >
                            선택
                          </button>
                        ) : !productPlacement(p) ? (
                          "· 치수 미확인"
                        ) : null}
                      </p>
                    ))}
                  </section>
                )}
                {failedOffers.length > 0 && (state.step === "room" || state.step === "pick") && (
                  <p role="alert">
                    {failedOffers.map((r) => ROLE_LABELS[r]).join(", ")} 상품 정보를 불러오지
                    못했어요.{" "}
                    <button
                      className="pc-button pc-secondary"
                      onClick={() => {
                        setLoaded((current) => {
                          const next = { ...current };
                          for (const r of failedOffers) delete next[r];
                          return next;
                        });
                        setAttempt((value) => value + 1);
                      }}
                    >
                      추천 상품 다시 불러오기
                    </button>
                  </p>
                )}
              </>
            ) : (
              <OfficeBoard state={office} quoteNote="배송비·설치비 별도" />
            )}
          </section>
        </div>
        <ConsultDock messageCount={chat.messages.length}>
          {chatPanel}
          {!ready && chat.error && (
            <button type="button" className="pc-button pc-secondary" onClick={retry}>
              상담 기록 다시 불러오기
            </button>
          )}
        </ConsultDock>
      </div>
    </ConsultControls.Provider>
  );
}
