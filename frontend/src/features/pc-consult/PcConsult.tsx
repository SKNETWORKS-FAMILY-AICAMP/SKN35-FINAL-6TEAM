import {
  useCallback,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
  type ReactNode,
} from "react";
import type { ChatMessage } from "../../api/client";
import type { ConsultDataSource } from "./data/ConsultDataSource";
import { ReviewScreen, SurveyScreen, TypeScreen } from "./components/SurveyScreen";
import { CandidateScreen } from "./components/CandidateScreen";
import { BudgetScreen } from "./components/BudgetScreen";
import { PaymentScreen, QuoteScreen, SavedScreen } from "./components/QuoteScreen";
import { SummaryPanel } from "./components/SummaryPanel";
import type { ProductVisualMap } from "./components/PartVisual";
import {
  categoryBudget,
  consultReducer,
  currentCategory,
  currentQuote,
  initialConsultState,
  isSelectionComplete,
  surveyErrors,
  type ConsultEvent,
  type ConsultState,
} from "./state";
import { CATEGORY_LABELS, selectionLines, type CandidateRequest, type Survey } from "./types";
import { PurchaseHistory } from "./components/PurchaseHistory";
import type { DesignRevision } from "./designRevision";
import { pickList } from "./partPick";
import type { QuoteIntake } from "./quoteIntake";
import type { ScreenLine } from "./consultTranscript";
import { useScreenSpeech, type Recorder } from "./useScreenSpeech";
import "./pcConsult.css";

/** 서버 응답과 진행 표시. 사람이 화면을 움직인 것이 아닙니다. */
const SYSTEM_EVENTS = new Set<ConsultEvent["type"]>([
  "REQUEST",
  "PROGRESS",
  "CANDIDATES",
  "ERROR",
  "QUOTE_REQUEST",
  "QUOTE_READY",
  "CONFIRMED",
  "BUDGET_PROPOSAL",
]);

/** 손으로 화면을 움직였는지. 말로 부탁한 동작, 자동으로 담은 부품, 다시 설계한 시작은 빼고 셉니다. */
function byHand(event: ConsultEvent) {
  if (SYSTEM_EVENTS.has(event.type)) return false;
  if ("spoken" in event && event.spoken) return false;
  if ("automatic" in event && event.automatic) return false;
  return !(event.type === "START" && event.revision);
}

export function PcConsult({
  source,
  sessionId,
  onPurchaseHome,
  chatRevision,
  onContext,
  embedded = false,
  onTransition,
  onAcceptedTransition,
  renderLayout,
  initialSurvey,
  requestedDiscountPercent,
  onStateChange,
  messages,
  say,
}: {
  source: ConsultDataSource;
  /** 상담 서버 세션 번호. 있으면 상담 번호로 그대로 씁니다(실제 백엔드). 없으면 시연용 번호를 만듭니다. */
  sessionId?: string;
  onPurchaseHome?: () => void;
  chatRevision?: number;
  /** 서버 대화가 지금 설문과 고른 부품을 알 수 있게 넘겨 줍니다. */
  onContext?: (survey: Survey | null, selected: import("./types").SelectionMap) => void;
  embedded?: boolean;
  onTransition?: (event: ConsultEvent, previous: ConsultState, next: ConsultState) => Promise<void>;
  onAcceptedTransition?: (event: ConsultEvent, previous: ConsultState, next: ConsultState) => void;
  /**
   * The shell places intake inside voice consultation without remounting this controller.
   * send 는 대화 칸에서 보낸 말을 받습니다. 화면이 알아들은 말은 바로 처리하고, 나머지는 record 로 상담 서버에 보냅니다.
   */
  renderLayout?: (
    content: ReactNode,
    intake: boolean,
    summary: ReactNode,
    screen: ConsultState["screen"],
    send: (text: string, record: Recorder) => Promise<void>,
    pending: boolean,
  ) => ReactNode;
  initialSurvey?: Survey;
  requestedDiscountPercent?: number;
  onStateChange?: (state: ConsultState) => void;
  /** 대화 칸의 말. 화면이 물은 것에 대한 대답인지 볼 때 씁니다. */
  messages?: readonly ChatMessage[];
  /** 화면이 대화 칸에 줄을 적습니다. */
  say?: (line: ScreenLine) => void;
}) {
  const initial = () => {
    let initialState = embedded
      ? consultReducer(initialConsultState(), { type: "ENTER", account: "personal" })
      : initialConsultState();
    if (initialSurvey) {
      initialState = consultReducer(initialState, {
        type: "CHOOSE_MODE",
        mode: initialSurvey.mode,
      });
      initialState = consultReducer(initialState, { type: "SURVEY_REVIEW", survey: initialSurvey });
    }
    return initialState;
  };
  const [state, rawDispatch] = useReducer(consultReducer, undefined, initial);
  // View-only image lookup retains earlier quote products without changing stored quote items.
  const [productVisuals, setProductVisuals] = useState<ProductVisualMap>({});
  useEffect(() => {
    setProductVisuals((previous) => {
      const additions = selectionLines(state.selected)
        .map(({ part }) => part)
        .filter((part) => !previous[part.source_key]);
      if (!additions.length) return previous;
      return {
        ...previous,
        ...Object.fromEntries(
          additions.map((part) => [
            part.source_key,
            { image_url: part.image_url, brand: part.brand },
          ]),
        ),
      };
    });
  }, [state.selected]);
  useEffect(() => onStateChange?.(state), [state, onStateChange]);
  const stateRef = useRef(state);
  const transition = useRef(onTransition);
  const acceptedTransition = useRef(onAcceptedTransition);
  useEffect(() => {
    transition.current = onTransition;
    acceptedTransition.current = onAcceptedTransition;
  }, [onTransition, onAcceptedTransition]);
  // 손으로 화면을 움직인 횟수. 말로 맡겨 둔 일은 이 수가 바뀌면 그만둡니다.
  const touched = useRef(0);
  const dispatch = useCallback((event: ConsultEvent) => {
    const previous = stateRef.current;
    const next = consultReducer(previous, event);
    if (previous === next) return;
    if (byHand(event)) touched.current += 1;
    stateRef.current = next;
    rawDispatch(event);
    acceptedTransition.current?.(event, previous, next);
    void transition.current?.(event, previous, next);
  }, []);
  // Results enter the consultation after the same completed work has reached the office.
  /** settle 은 연출을 기다린 뒤 실제로 반영할 사건을 정합니다(그사이 바뀐 것을 반영할 때). */
  const deliver = useCallback(async (event: ConsultEvent, settle?: () => ConsultEvent) => {
    const previous = stateRef.current;
    const next = consultReducer(previous, event);
    if (previous === next) return;
    await transition.current?.(event, previous, next);
    if (stateRef.current !== previous) return;
    const settled = settle?.() ?? event;
    stateRef.current = next;
    rawDispatch(settled);
    acceptedTransition.current?.(settled, previous, next);
  }, []);
  const [draft, setDraft] = useState<Survey | null>(null);
  useEffect(() => {
    if (state.screen === "survey" || state.screen === "review") {
      const survey = state.screen === "survey" ? (draft ?? state.survey) : state.survey;
      onContext?.(survey && !Object.keys(surveyErrors(survey)).length ? survey : null, {});
    } else {
      onContext?.(state.plan ? state.survey : null, state.selected);
    }
  }, [onContext, state.screen, state.plan, state.survey, state.selected, draft]);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState("");
  const [replanning, setReplanning] = useState(false);
  const replanLock = useRef(false);
  const [revisionError, setRevisionError] = useState("");
  const [retry, setRetry] = useState(0);
  const [quoteRetry, setQuoteRetry] = useState(0);
  const requestSequence = useRef(0);
  const saving = useRef(false);
  const content = useRef<HTMLDivElement>(null);
  const lastFocus = useRef<string | null>(null);
  const budgetSource = useMemo<ConsultDataSource>(() => {
    if (state.screen !== "budget") return source;
    // Each visit owns its preview request; a cancelled preview cannot reuse a newer visit's ID.
    let budgetRequestId: number | null = null;
    return {
      ...source,
      async rebalance(input, amount) {
        const requestId = ++requestSequence.current;
        budgetRequestId = requestId;
        dispatch({ type: "REQUEST", requestId });
        dispatch({
          type: "PROGRESS",
          requestId,
          progress: { phase: "design", completed: 0, total: 0 },
        });
        try {
          return await source.rebalance(input, amount);
        } catch (error) {
          dispatch({
            type: "ERROR",
            requestId,
            message: error instanceof Error ? error.message : "예산을 나누지 못했습니다.",
          });
          throw error;
        }
      },
      async getCandidates(input, onProgress) {
        const requestId = budgetRequestId ?? ++requestSequence.current;
        try {
          const result = await source.getCandidates(input, (progress) => {
            dispatch({ type: "PROGRESS", requestId, progress });
            onProgress?.(progress);
          });
          await deliver({ type: "CANDIDATES", requestId, result });
          return result;
        } catch (error) {
          dispatch({
            type: "ERROR",
            requestId,
            message: error instanceof Error ? error.message : "새 후보를 불러오지 못했습니다.",
          });
          throw error;
        }
      },
    };
  }, [source, dispatch, deliver, state.screen]);
  const category = currentCategory(state);
  const complete = isSelectionComplete(state);
  const quote = currentQuote(state);
  const request = useMemo<CandidateRequest | null>(() => {
    if (!state.survey || !state.plan || !category) return null;
    // Ordinary steps may replace the later configuration; quote edits preserve it.
    const selected =
      state.survey.mode === "new" && !state.editingCategory
        ? Object.fromEntries(
            Object.entries(state.selected).filter(([key]) =>
              state.plan!.steps.slice(0, state.stepIndex + 1).includes(key as typeof category),
            ),
          )
        : state.selected;
    return {
      survey: state.survey,
      category,
      selected,
      budget: categoryBudget(state.survey, state.plan, selected, category),
      color: state.conditions.color,
      note: state.conditions.note,
      cpuBrand: state.revision?.cpuBrand,
      requestedDiscountPercent,
    };
  }, [
    state.survey,
    state.plan,
    state.selected,
    state.conditions,
    state.revision,
    state.editingCategory,
    state.stepIndex,
    category,
    requestedDiscountPercent,
  ]);
  const { send, waiting: speechWaiting } = useScreenSpeech({
    state,
    stateRef,
    dispatch,
    touched,
    messages: messages ?? [],
    say,
    draft,
    setDraft,
    budget: request?.budget ?? 0,
    starting,
    start,
    revise,
    startIntake,
    live: sessionId !== undefined,
    retry: () => setRetry((value) => value + 1),
    retryQuote: () => setQuoteRetry((value) => value + 1),
  });

  useEffect(() => {
    if (replanning || state.screen !== "selection" || !state.awaitingSelection || !request) return;
    const requestId = ++requestSequence.current;
    let active = true;
    dispatch({ type: "REQUEST", requestId });
    source
      .getCandidates(request, (progress) => {
        if (active) dispatch({ type: "PROGRESS", requestId, progress });
      })
      .then(
        async (result) => {
          if (!active) return;
          await deliver({ type: "CANDIDATES", requestId, result });
          const current = stateRef.current;
          if (
            !active ||
            replanLock.current ||
            !current.revision ||
            current.quotes.length ||
            current.selected[request.category] ||
            current.candidates !== result ||
            result.handoff?.required
          )
            return;
          // 쿨러 후보에 섞인 케이스 팬은 쿨러로 담을 수 없습니다.
          const list = pickList(result);
          const candidate = list.find((item) => item.recommended) ?? list[0];
          if (candidate && ["PASS", "CONDITIONAL"].includes(candidate.validation.status))
            dispatch({
              type: "SELECT",
              candidate,
              automatic: true,
              ...(request.category === "cooler" ? { fans: [] } : {}),
            });
        },
        (failure: unknown) => {
          if (active)
            dispatch({
              type: "ERROR",
              requestId,
              message: failure instanceof Error ? failure.message : "후보를 불러오지 못했습니다.",
            });
        },
      );
    return () => {
      active = false;
    };
  }, [
    source,
    request,
    state.screen,
    state.awaitingSelection,
    replanning,
    retry,
    chatRevision,
    dispatch,
    deliver,
  ]);

  useEffect(() => {
    if (replanning || state.screen !== "selection" || !complete || !state.survey) return;
    const requestId = ++requestSequence.current;
    let active = true;
    dispatch({ type: "QUOTE_REQUEST", requestId });
    source
      .createQuote({
        consultationId: state.consultationId,
        version: state.quotes.length + 1,
        survey: state.survey,
        selected: state.selected,
        requestedDiscountPercent,
      })
      .then(
        (result) => {
          // 말로 부탁해 기다리던 견적이면 대화 칸의 알림은 화면 답이 맡습니다.
          // 연출을 기다리는 동안 말로 부탁할 수도 있어 반영하는 순간에 봅니다.
          if (active)
            void deliver({ type: "QUOTE_READY", requestId, quote: result }, () => ({
              type: "QUOTE_READY",
              requestId,
              quote: result,
              ...(speechWaiting() ? { spoken: true as const } : {}),
            }));
        },
        (failure: unknown) => {
          if (active)
            dispatch({
              type: "ERROR",
              requestId,
              message: failure instanceof Error ? failure.message : "견적을 만들지 못했습니다.",
            });
        },
      );
    return () => {
      active = false;
    };
  }, [
    source,
    complete,
    replanning,
    state.screen,
    state.survey,
    state.consultationId,
    state.selected,
    state.quotes.length,
    quoteRetry,
    dispatch,
    deliver,
    requestedDiscountPercent,
    speechWaiting,
  ]);

  useEffect(() => {
    const position = `${state.screen}:${category ?? ""}`;
    if (
      embedded &&
      !content.current?.closest("dialog") &&
      lastFocus.current !== null &&
      lastFocus.current !== position
    )
      content.current?.scrollIntoView({ block: "start" });
    content.current?.focus({ preventScroll: true });
    if (!embedded) window.scrollTo({ top: 0, behavior: "instant" });
    lastFocus.current = position;
  }, [state.screen, category, embedded]);

  const startLock = useRef(false);
  /** 확인한 설문으로 상담을 시작합니다. 실패하면 화면에 띄운 문구를 돌려줍니다. */
  async function start(spoken?: true): Promise<{ error?: string } | null> {
    // 말로 시작하면 같은 순간에 설문을 확인 화면으로 넘긴 뒤 부르므로 최신 상태에서 읽습니다.
    const survey = stateRef.current.survey;
    if (!survey || startLock.current) return null;
    startLock.current = true;
    setStarting(true);
    setStartError("");
    try {
      const plan = await source.planConsultation(survey);
      const consultationId = newConsultationId();
      dispatch({ type: "START", survey, plan, consultationId, ...(spoken && { spoken }) });
      return {};
    } catch (failure) {
      const message = failure instanceof Error ? failure.message : "상담을 준비하지 못했습니다.";
      setStartError(message);
      return { error: message };
    } finally {
      startLock.current = false;
      setStarting(false);
    }
  }
  function newConsultationId() {
    return (
      sessionId ??
      (typeof crypto.randomUUID === "function"
        ? crypto.randomUUID()
        : `demo-${Date.now()}-${Math.random().toString(36).slice(2)}`)
    );
  }
  async function startIntake(intake: QuoteIntake, record: () => Promise<boolean>) {
    const current = stateRef.current;
    if (current.screen !== "type" || !(await record()) || stateRef.current !== current) return;
    setDraft(null);
    dispatch({ type: "CHOOSE_MODE", mode: "new", intake });
  }
  async function revise(change: DesignRevision, record: () => Promise<boolean>) {
    const current = stateRef.current;
    if (
      replanLock.current ||
      current.savePending ||
      !current.survey ||
      !["selection", "budget", "quote"].includes(current.screen) ||
      current.receipt
    )
      return;
    replanLock.current = true;
    setReplanning(true);
    setRevisionError("");
    try {
      if (!(await record())) return;
      if (
        change.cpuBrand &&
        current.survey.mode === "replacement" &&
        !current.plan?.steps.includes("cpu")
      ) {
        setRevisionError(
          "현재 교체 설계에 CPU가 없습니다. 설문에서 CPU 교체 조건을 확인해 주세요.",
        );
        return;
      }
      const survey = { ...current.survey, budget: change.budget ?? current.survey.budget };
      const plan = await source.planConsultation(survey);
      const consultationId = newConsultationId();
      dispatch({
        type: "START",
        survey,
        plan,
        consultationId,
        revision: { ...current.revision, ...change },
      });
    } catch (error) {
      setRevisionError(
        error instanceof Error ? error.message : "재설계 요청을 처리하지 못했습니다.",
      );
    } finally {
      replanLock.current = false;
      setReplanning(false);
    }
  }
  async function confirm(acceptConditions = false) {
    if (!quote || saving.current) return;
    saving.current = true;
    const requestId = ++requestSequence.current;
    dispatch({ type: "CONFIRM_REQUEST", requestId });
    try {
      const receipt = await source.confirmQuote({
        quote_id: quote.quote_id,
        version: quote.version,
        acceptConditions,
      });
      await deliver({ type: "CONFIRMED", requestId, receipt });
    } catch (failure) {
      dispatch({
        type: "ERROR",
        requestId,
        message:
          failure instanceof Error
            ? failure.message
            : "견적을 저장하지 못했습니다. 다시 시도해 주세요.",
      });
    } finally {
      saving.current = false;
    }
  }
  function editSurvey() {
    setDraft(state.survey);
    setStartError("");
    dispatch({ type: "EDIT_SURVEY" });
  }
  function back() {
    if (state.editingCategory) dispatch({ type: "CANCEL_EDIT" });
    else if (state.stepIndex > 0) dispatch({ type: "VISIT_STEP", index: state.stepIndex - 1 });
    else editSurvey();
  }
  const showSteps =
    state.plan && ["selection", "budget", "quote", "saved", "payment"].includes(state.screen);
  const showSummary = state.survey && state.plan && ["selection", "budget"].includes(state.screen);
  const selectionSummary = showSummary ? (
    <SummaryPanel
      selected={state.selected}
      budget={state.survey!.budget}
      steps={state.plan!.steps}
      needsReview={state.needsReview}
      onVisit={
        state.screen === "selection" && !state.quotePending && !state.editingCategory
          ? (index) => dispatch({ type: "VISIT_STEP", index })
          : undefined
      }
    />
  ) : null;
  const phaseIndex = ["start", "type"].includes(state.screen)
    ? 0
    : ["survey", "review"].includes(state.screen)
      ? 1
      : ["selection", "budget"].includes(state.screen)
        ? 2
        : 3;
  const Content = embedded ? "div" : "main";
  const screen = (
    <div className={`pc-app${embedded ? " pc-embedded" : ""}`}>
      <a className="pc-skip" href="#pc-main-content">
        본문으로 건너뛰기
      </a>
      {state.screen !== "start" && (
        <nav className="pc-journey" aria-label="상담 진행 단계">
          {["상담 선택", "요구사항 작성", "부품 구성", "견적 · 승인"].map((label, index) => (
            <div
              key={label}
              className={index === phaseIndex ? "pc-current" : index < phaseIndex ? "pc-done" : ""}
              aria-current={index === phaseIndex ? "step" : undefined}
            >
              <span>{index < phaseIndex ? "✓" : `0${index + 1}`}</span>
              {label}
            </div>
          ))}
        </nav>
      )}
      {replanning && <p role="status">변경 요청을 확인하고 새 설계를 준비하고 있습니다.</p>}
      {revisionError && (
        <p className="pc-error" role="alert">
          {revisionError}
        </p>
      )}
      {!replanning && state.revision && state.screen === "selection" && (
        <p role="status">
          총예산 {state.survey?.budget.toLocaleString("ko-KR")}원
          {state.revision.cpuBrand && ` · ${state.revision.cpuBrand} CPU`}으로 다시 구성하고
          있습니다.
          {state.candidates &&
            !state.candidates.passed.length &&
            " 이 조건에서 자동으로 선택할 후보가 없습니다."}
        </p>
      )}
      <Content
        inert={replanning}
        className={`pc-main${state.screen === "start" ? " pc-main-start" : ""}`}
      >
        {showSteps && (
          <nav className="pc-steps" aria-label="부품 구성 순서">
            {state.plan!.steps.map((step, index) => {
              const stale = state.needsReview.includes(step);
              const selected = Boolean(state.selected[step]);
              return (
                <button
                  type="button"
                  key={step}
                  className={`${step === category && state.screen === "selection" ? "pc-current" : ""}${selected ? " pc-selected" : ""}${stale ? " pc-stale" : ""}`}
                  aria-current={
                    step === category && state.screen === "selection" ? "step" : undefined
                  }
                  disabled={
                    state.screen !== "selection" ||
                    state.quotePending ||
                    Boolean(state.editingCategory) ||
                    (!selected && index !== state.stepIndex)
                  }
                  onClick={() => dispatch({ type: "VISIT_STEP", index })}
                >
                  <span>{stale ? "!" : selected ? "✓" : index + 1}</span>
                  {CATEGORY_LABELS[step]}
                  {stale && <small>다시 확인 필요</small>}
                </button>
              );
            })}
          </nav>
        )}
        <div className={showSummary && !renderLayout ? "pc-workspace" : "pc-single"}>
          <div id="pc-main-content" className="pc-content" tabIndex={-1} ref={content}>
            {source.purchases &&
              (state.screen === "type" ||
                (state.screen === "survey" && state.survey?.mode === "replacement")) && (
                <button
                  type="button"
                  className="pc-button pc-secondary"
                  onClick={() => setHistoryOpen(true)}
                >
                  {state.screen === "type" ? "마이페이지" : "구매 이력에서 부품 불러오기"}
                </button>
              )}
            {historyOpen && source.purchases && (
              <PurchaseHistory
                load={source.purchases}
                onClose={() => setHistoryOpen(false)}
                onUse={(owned) => {
                  if (state.screen === "survey" && state.survey?.mode === "replacement") {
                    setDraft({ ...(draft ?? state.survey), owned });
                  } else {
                    setDraft(null);
                    dispatch({ type: "CHOOSE_MODE", mode: "replacement", owned });
                  }
                  setHistoryOpen(false);
                }}
              />
            )}
            {state.screen === "type" && (
              <TypeScreen
                onChoose={(mode) => {
                  setDraft(null);
                  dispatch({ type: "CHOOSE_MODE", mode });
                }}
              />
            )}
            {state.screen === "survey" && state.survey && (
              <SurveyScreen
                survey={draft ?? state.survey}
                onChange={setDraft}
                source={source}
                onNext={() => dispatch({ type: "SURVEY_REVIEW", survey: draft ?? state.survey! })}
                onBack={() => dispatch({ type: "ENTER", account: state.account })}
              />
            )}
            {state.screen === "review" && state.survey && (
              <ReviewScreen
                survey={state.survey}
                onEdit={editSurvey}
                onStart={() => void start()}
                loading={starting}
                error={startError}
              />
            )}
            {state.screen === "selection" &&
              category &&
              request &&
              (complete ? (
                <section className="pc-loading" aria-busy={state.quotePending}>
                  <div className="pc-spinner" />
                  <h1>
                    {state.quotePending
                      ? "견적팀이 전체 구성을 확인하고 있습니다."
                      : "견적을 완성하지 못했습니다."}
                  </h1>
                  {state.error && (
                    <>
                      <p className="pc-error" role="alert">
                        {state.error}
                      </p>
                      <div className="pc-actions">
                        <button
                          className="pc-button pc-primary"
                          onClick={() => setQuoteRetry((value) => value + 1)}
                        >
                          다시 시도
                        </button>
                        <button
                          className="pc-button pc-secondary"
                          onClick={() => dispatch({ type: "VISIT_STEP", index: 0 })}
                        >
                          부품 다시 고르기
                        </button>
                        {state.editingCategory && (
                          <button
                            className="pc-button pc-secondary"
                            onClick={() => dispatch({ type: "CANCEL_EDIT" })}
                          >
                            이전 견적으로 돌아가기
                          </button>
                        )}
                      </div>
                    </>
                  )}
                </section>
              ) : (
                <>
                  <CandidateScreen
                    key={`${category}-${state.conditions.color}-${retry}-${state.plan?.allocations[category]}`}
                    category={category}
                    result={state.candidates}
                    progress={state.progress}
                    pending={state.requestId !== null || (!state.candidates && !state.error)}
                    error={state.error}
                    budget={request.budget}
                    selectedCooler={state.selected.cooler}
                    onChoose={(candidate, allowUnknown, fans) =>
                      dispatch({ type: "SELECT", candidate, allowUnknown, fans })
                    }
                    onRetry={() => setRetry((value) => value + 1)}
                    onMoreGpu={
                      category === "gpu"
                        ? async (previous) => {
                            const result = await source.getCandidates(request);
                            dispatch({ type: "MORE_GPU_CANDIDATES", previous, result });
                            return result;
                          }
                        : undefined
                    }
                    onBudget={() => dispatch({ type: "OPEN_BUDGET" })}
                    onBack={back}
                    onEditSurvey={
                      state.editingCategory
                        ? () =>
                            dispatch({
                              type: "SET_CONDITIONS",
                              color: "",
                              note: state.conditions.note,
                            })
                        : editSurvey
                    }
                    canBudget={state.survey?.mode === "new"}
                    editing={Boolean(state.editingCategory)}
                  />
                  {state.conditions.note && (
                    <p className="pc-notice">변경 요청 메모: {state.conditions.note}</p>
                  )}
                </>
              ))}
            {state.screen === "budget" && request && (
              <BudgetScreen
                source={budgetSource}
                request={request}
                onApply={(proposal) => {
                  dispatch({ type: "BUDGET_PROPOSAL", proposal });
                  dispatch({ type: "ACCEPT_BUDGET" });
                }}
                onCancel={() => dispatch({ type: "REJECT_BUDGET" })}
              />
            )}
            {state.screen === "quote" && quote && state.survey && (
              <QuoteScreen
                key={quote.version}
                quotes={state.quotes}
                products={productVisuals}
                budget={state.survey.budget}
                pending={state.savePending}
                error={state.error}
                onEdit={(editCategory, color, note) =>
                  dispatch({ type: "EDIT_QUOTE", category: editCategory, color, note })
                }
                onConfirm={(acceptConditions) => void confirm(acceptConditions)}
                onSaved={() => {
                  if (state.receipt) dispatch({ type: "SHOW_SAVED" });
                }}
              />
            )}
            {state.screen === "saved" && state.receipt && state.survey && (
              <SavedScreen
                receipt={state.receipt}
                products={productVisuals}
                onQuote={() => dispatch({ type: "VIEW_QUOTE" })}
                onPayment={() => dispatch({ type: "PAYMENT" })}
              />
            )}
            {state.screen === "payment" && state.receipt && (
              <PaymentScreen
                receipt={state.receipt}
                products={productVisuals}
                onQuote={() => dispatch({ type: "VIEW_QUOTE" })}
                purchase={source.purchase}
                onHome={() => {
                  dispatch({ type: "COMPLETE_DEMO_PAYMENT" });
                  onPurchaseHome?.();
                }}
              />
            )}
          </div>
          {!renderLayout && selectionSummary}
        </div>
      </Content>
    </div>
  );
  return renderLayout
    ? renderLayout(
        screen,
        ["type", "survey", "review"].includes(state.screen),
        selectionSummary,
        state.screen,
        send,
        replanning || state.savePending,
      )
    : screen;
}
