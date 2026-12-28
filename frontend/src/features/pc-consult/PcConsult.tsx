import {
  useCallback,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { flushSync } from "react-dom";
import { PcConsultRequestError } from "./data/apiSource";
import type { ConsultDataSource } from "./data/ConsultDataSource";
import { ReviewScreen, SurveyScreen, TypeScreen } from "./components/SurveyScreen";
import { CandidateScreen } from "./components/CandidateScreen";
import { BudgetScreen } from "./components/BudgetScreen";
import { PaymentScreen, QuoteScreen } from "./components/QuoteScreen";
import { SummaryPanel } from "./components/SummaryPanel";
import type { ProductVisualMap } from "./components/PartVisual";
import {
  blankSurvey,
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
import { designRevision, spokenGpuBudget, type DesignRevision } from "./designRevision";
import { revisitMove, UPGRADE_NOTE, type PartRevisit, type RevisitMove } from "./partRevisit";
import {
  acceptRecommendation,
  commandText,
  nextStep,
  useScreenCommand,
  type ScreenCommand,
} from "../chat/screenCommands";
import {
  needsTowerBudget,
  quoteIntake,
  replacementIntake,
  surveyAnswer,
  officeOnly,
  withIntegrated,
} from "./quoteIntake";
import { automaticSelection, verifiedQuote } from "./recommendation";
import { chipHint, chipMode } from "./stepChips";
import "./pcConsult.css";

const towerBudgetQuestion =
  "현재 견적은 본체 부품만 포함합니다. 모니터 비용을 뺀 본체 예산은 얼마인가요?";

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
  /** The shell places intake inside voice consultation without remounting this controller. */
  renderLayout?: (
    content: ReactNode,
    intake: boolean,
    summary: ReactNode,
    screen: ConsultState["screen"],
    revise: (change: DesignRevision, record: () => Promise<boolean>) => Promise<void>,
    revisionPending: boolean,
    onWorkspaceCommand: ScreenCommand,
    /** 말로 부탁한 부품 다시 고르기. 화면 명령이 받지 않은 말에만 씁니다. */
    revisit: (request: PartRevisit) => Promise<RevisitMove | null>,
  ) => ReactNode;
  initialSurvey?: Survey;
  requestedDiscountPercent?: number;
  onStateChange?: (state: ConsultState) => void;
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
  const [bulk, setBulk] = useState(false);
  const bulkActive = useRef(false);
  const dispatch = useCallback((event: ConsultEvent) => {
    const previous = stateRef.current;
    const next = consultReducer(previous, event);
    if (previous === next) return false;
    if (
      bulkActive.current &&
      !["REQUEST", "PROGRESS", "CANDIDATES", "QUOTE_REQUEST", "ERROR"].includes(event.type) &&
      !(event.type === "SELECT" && event.automatic)
    ) {
      bulkActive.current = false;
      setBulk(false);
    }
    stateRef.current = next;
    rawDispatch(event);
    acceptedTransition.current?.(event, previous, next);
    void transition.current?.(event, previous, next);
    return true;
  }, []);
  // Results enter the consultation after the same completed work has reached the office.
  const deliver = useCallback(async (event: ConsultEvent) => {
    const previous = stateRef.current;
    const next = consultReducer(previous, event);
    if (previous === next) return;
    await transition.current?.(event, previous, next);
    if (stateRef.current !== previous) return;
    stateRef.current = next;
    rawDispatch(event);
    acceptedTransition.current?.(event, previous, next);
  }, []);
  const pendingIntake = useRef<Survey | null>(null);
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
  const recovering = useRef(false);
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
  const editingDraft =
    quote?.status === "DRAFT" &&
    !state.receipt &&
    !state.savePending &&
    (state.screen === "quote" ||
      (state.screen === "selection" && !!state.editingCategory && state.awaitingSelection));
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

  useEffect(() => {
    if (replanning || state.screen !== "selection" || !state.awaitingSelection || !request) return;
    // 추천 수락 답변이 대화에 추가되어도 고객에게 이미 표시한 후보는 다시 뽑지 않습니다.
    if (bulkActive.current && stateRef.current.candidates && stateRef.current.requestId === null)
      return;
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
          recovering.current = false;
          await deliver({ type: "CANDIDATES", requestId, result });
          const current = stateRef.current;
          if (
            !active ||
            replanLock.current ||
            bulkActive.current ||
            !current.revision ||
            current.quotes.length ||
            current.selected[request.category] ||
            current.candidates !== result ||
            result.handoff?.required
          )
            return;
          const selection = automaticSelection(result, request.budget);
          if (selection) dispatch({ type: "SELECT", ...selection, automatic: true });
          else
            setRevisionError(
              CATEGORY_LABELS[request.category] +
                "의 예산·호환성·추천 근거를 모두 확인하지 못했습니다. 해당 후보를 확인해 주세요.",
            );
        },
        async (failure: unknown) => {
          if (!active) return;
          // 설계가 무효화되면 같은 후보 요청을 반복하지 않고 새 설계를 한 번만 받는다.
          if (
            failure instanceof PcConsultRequestError &&
            failure.status === 409 &&
            failure.message.includes("설문이 바뀌었습니다") &&
            !recovering.current
          ) {
            recovering.current = true;
            try {
              const plan = await source.planConsultation(request.survey);
              if (active) {
                const current = stateRef.current;
                bulkActive.current = false;
                setBulk(false);
                dispatch({
                  type: "START",
                  plan,
                  survey: request.survey,
                  consultationId: current.consultationId,
                });
                setRevisionError("상담 조건이 변경되어 새 설계의 첫 부품부터 다시 확인해 주세요.");
              }
              return;
            } catch (error) {
              failure = error;
            }
          }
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
    if (
      !bulk ||
      !bulkActive.current ||
      state.candidates !== stateRef.current.candidates ||
      stateRef.current.screen !== "selection" ||
      state.screen !== "selection" ||
      !category ||
      !request ||
      !state.candidates ||
      state.requestId !== null
    )
      return;
    const result = state.candidates;
    const locked = state.editingCategory === category ? undefined : state.selected[category];
    const selection = automaticSelection(result, request.budget, locked);
    if (selection && dispatch({ type: "SELECT", ...selection, automatic: true })) return;
    setRevisionError(
      result.basis === "demo"
        ? "RAG 추천은 판매점에 로그인한 상담에서 이용할 수 있습니다."
        : CATEGORY_LABELS[category] +
            "의 예산·호환성·추천 근거를 모두 확인하지 못했습니다. 해당 후보를 확인해 주세요.",
    );
    bulkActive.current = false;
    setBulk(false);
  }, [bulk, state, category, request, dispatch]);

  useEffect(() => {
    if (replanning || state.screen !== "selection" || !complete || !state.survey) return;
    const requestId = ++requestSequence.current;
    let active = true;
    const survey = state.survey;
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
          if (!active) return;
          if (
            (bulkActive.current || state.revision || (sessionId && survey.mode === "new")) &&
            !verifiedQuote(result, survey.budget, survey.mode === "new" || !!state.selected.ram)
          ) {
            dispatch({
              type: "ERROR",
              requestId,
              message: "최종 조합 검증을 통과하지 못했습니다. 부품 선택을 확인해 주세요.",
            });
            return;
          }
          bulkActive.current = false;
          setBulk(false);
          void deliver({ type: "QUOTE_READY", requestId, quote: result });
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
    state.revision,
    sessionId,
    quoteRetry,
    dispatch,
    deliver,
    requestedDiscountPercent,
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

  const planning = useRef(false);
  async function start(survey = state.survey, resolveSpoken = false) {
    if (!survey || planning.current) return;
    const previous = stateRef.current;
    planning.current = true;
    setStarting(true);
    setStartError("");
    try {
      if (resolveSpoken && survey.mode === "replacement") {
        const owned = { ...survey.owned };
        for (const entry of Object.values(owned)) {
          if (entry.part || entry.part_id) continue;
          const query = entry.name
            .replace(/^(?:라이젠|ryzen)\s*(?:[3579]\s+)?(?=\d{4})/i, "")
            .replace(/^(rtx|gtx|rx)\s*(?=\d)/i, "$1 ");
          const matches = await source.searchParts(entry.category, query);
          const key = (name: string) =>
            name
              .toLowerCase()
              .replace(/라이젠/g, "ryzen")
              .replace(/^(?:amd|nvidia|intel)\s*/, "")
              .replace(/^geforce\s*/, "")
              .replace(/[\s-]/g, "");
          const wanted = key(entry.name);
          const exact = matches.filter((p) =>
            [p.name, p.specs.model_number, p.specs.chipset].some((n) => {
              if (typeof n !== "string") return false;
              const model = key(n);
              return (
                model === wanted ||
                (/^ryzen\d{4}[a-z0-9]*$/.test(wanted) &&
                  model.replace(/^ryzen[3579](?=\d{4})/, "ryzen") === wanted)
              );
            }),
          );
          const match = exact.length === 1 ? exact[0] : null;
          if (stateRef.current !== previous) return;
          if (match)
            owned[entry.category] = { category: entry.category, name: match.name, part: match };
          else {
            setDraft({ ...survey, owned });
            dispatch({ type: "EDIT_SURVEY" });
            setStartError(
              entry.name +
                (matches.length
                  ? "의 정확한 모델을 검색 결과에서 골라 주세요."
                  : "의 판매점 사양을 찾지 못했습니다. 보유 부품의 모델명을 확인해 주세요."),
            );
            return;
          }
        }
        survey = { ...survey, owned };
      }
      const plan = await source.planConsultation(survey);
      if (stateRef.current !== previous) return;
      const consultationId = newConsultationId();
      dispatch({ type: "START", survey, plan, consultationId });
    } catch (failure) {
      setStartError(failure instanceof Error ? failure.message : "상담을 준비하지 못했습니다.");
    } finally {
      planning.current = false;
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
  function chooseMode(mode: Survey["mode"], spoken?: string, owned?: Survey["owned"]) {
    const pending = pendingIntake.current;
    pendingIntake.current = null;
    const initial = { ...blankSurvey(mode), ...pending, mode, ...(owned && { owned }) };
    if (spoken && !pending) initial.budget = 0;
    const survey = spoken ? (surveyAnswer(spoken, initial) ?? initial) : initial;
    dispatch({ type: "CHOOSE_MODE", mode, intake: survey });
    setDraft(survey);
    return survey;
  }
  useScreenCommand(
    (text) => {
      if (historyOpen || starting) return;
      if (state.screen === "type") {
        const replacement = replacementIntake(text);
        const intake = replacement ? null : quoteIntake(text);
        if (replacement || intake) {
          const survey = chooseMode(replacement ? "replacement" : "new", text);
          if (needsTowerBudget(text)) return towerBudgetQuestion;
          const missing = Object.values(surveyErrors(survey));
          if (missing.length) return missing.join(" ");
          if (/설문.{0,8}(?:먼저|확인)|먼저.{0,8}확인/.test(text))
            return "설문에서 입력한 조건을 확인해 주세요.";
          dispatch({ type: "SURVEY_REVIEW", survey });
          return start(survey, true).then(designReply);
        }
        const pending = surveyAnswer(
          text,
          pendingIntake.current ?? { ...blankSurvey("new"), budget: 0 },
        );
        if (pending) {
          pendingIntake.current = pending;
          if (needsTowerBudget(text)) return towerBudgetQuestion;
          const brand = designRevision(text)?.cpuBrand;
          if (brand) {
            const known = [
              pending.budget && pending.budget.toLocaleString("ko-KR") + "원",
              pending.purposes.includes("gaming") && "게임용",
              brand + " CPU",
            ].filter(Boolean);
            return (
              known.join(" · ") + "로 이해했어요. 새 PC 조립인지, 기존 PC 부품 교체인지 알려주세요."
            );
          }
          return "말씀하신 조건을 기억했어요. 새 PC 조립인지, 기존 PC 부품 교체인지 알려주세요.";
        }
        return;
      }
      if (!state.survey) return;
      const proceed =
        nextStep.test(text) ||
        /^(?:이대로|이 조건으로)\s*(?:시작|진행)(?:해\s*줘|할게요?)?$/.test(commandText(text));
      const current = state.screen === "survey" ? (draft ?? state.survey) : state.survey;
      const survey = surveyAnswer(text, current) ?? (proceed ? current : null);
      if (!survey) return;
      if (needsTowerBudget(text)) {
        setDraft(survey);
        if (state.screen === "review") dispatch({ type: "EDIT_SURVEY" });
        return towerBudgetQuestion;
      }
      const missing = Object.values(surveyErrors(survey));
      if (missing.length) {
        setDraft(survey);
        return missing.join(" ");
      }
      dispatch({ type: "SURVEY_REVIEW", survey });
      return start(survey, true).then(designReply);
    },
    ["type", "survey", "review"].includes(state.screen),
    state.screen,
  );
  function designReply() {
    const current = stateRef.current;
    if (current.screen !== "selection") return "설문과 설계 결과를 확인해 주세요.";
    if (current.survey?.purposes.includes("gaming")) {
      const { resolution, frameRate } = current.survey;
      return (
        "게임용 목표는 " +
        resolution.toUpperCase() +
        " " +
        frameRate +
        " FPS입니다. 부품 후보를 확인해 주세요."
      );
    }
    return "조건을 반영했습니다. 부품 후보를 확인해 주세요.";
  }
  const pendingGpuBudget = useRef<{
    plan: ConsultState["plan"];
    step: number;
    amount: number;
  } | null>(null);
  const workspaceCommand: ScreenCommand = (text) => {
    const current = stateRef.current;
    if (["selection", "budget", "quote"].includes(current.screen) && needsTowerBudget(text))
      return towerBudgetQuestion;
    if (acceptRecommendation.test(text)) {
      if (current.screen === "quote" || current.receipt)
        return "선택한 부품은 이미 견적에 담겨 있습니다.";
      if (current.screen === "selection" && isSelectionComplete(current))
        return current.error ?? "선택한 구성의 견적을 확인하고 있습니다.";
      return "부품 후보를 고르는 화면에서 AI 추천을 선택할 수 있습니다.";
    }
    if (
      current.survey &&
      ["selection", "quote"].includes(current.screen) &&
      designRevision(text)?.resolution === current.survey.resolution
    )
      return "이미 해당 해상도가 적용된 구성입니다. 현재 견적과 선택한 부품을 유지합니다.";
    if (
      current.screen !== "selection" ||
      current.survey?.mode !== "new" ||
      !request ||
      !current.plan ||
      bulkActive.current ||
      current.editingCategory
    )
      return;
    const pending = pendingGpuBudget.current;
    pendingGpuBudget.current = null;
    const asked = spokenGpuBudget(text);
    if (asked && !asked.explicit) {
      pendingGpuBudget.current = {
        plan: current.plan,
        step: current.stepIndex,
        amount: asked.amount,
      };
      return `GPU에 최대 ${asked.amount.toLocaleString("ko-KR")}원을 쓴다는 뜻인가요?`;
    }
    const amount =
      asked?.amount ??
      (pending?.plan === current.plan &&
      pending.step === current.stepIndex &&
      /^(?:(?:어어?|응|네)\s*)?(?:맞아(?:요)?|맞습니다|그래(?:요)?)$|^(?:응|네)$/.test(text)
        ? pending.amount
        : undefined);
    if (!amount) return;
    if (!current.plan.steps.includes("gpu"))
      return "내장 그래픽만 사용하는 구성입니다. 외장 GPU를 추가하려면 설문에서 내장 그래픽 전용 선택을 해제해 주세요.";
    if (current.selected.gpu)
      return "이미 선택한 GPU가 있습니다. GPU 단계에서 예산을 변경해 주세요.";
    if (amount > current.survey.budget)
      return "GPU 한도가 전체 예산보다 큽니다. 전체 예산 이내의 금액을 말씀해 주세요.";
    return source
      .rebalance({ ...request, category: "gpu", selected: current.selected }, amount)
      .then((proposal) => {
        const active = stateRef.current;
        if (
          active.plan !== current.plan ||
          active.selected !== current.selected ||
          active.screen !== current.screen ||
          active.stepIndex !== current.stepIndex
        )
          return "화면이 바뀌었습니다. 현재 구성에서 GPU 예산을 다시 알려주세요.";
        if (!proposal.feasible || proposal.alternatives.length)
          return "현재 선택한 부품과 전체 예산으로는 이 금액을 배정할 수 없습니다. 예산 조정 화면에서 대안을 확인해 주세요.";
        dispatch({ type: "GPU_BUDGET", allocations: proposal.allocations, amount });
        return `전체 예산은 유지하고 GPU 한도를 ${amount.toLocaleString("ko-KR")}원으로 적용했습니다.`;
      })
      .catch((failure: unknown) =>
        failure instanceof Error ? failure.message : "GPU 예산을 조정하지 못했습니다.",
      );
  };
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
        !change.budget &&
        !change.resolution &&
        !current.error &&
        (current.revision?.cpuBrand ?? designRevision(current.survey.problemNote)?.cpuBrand) ===
          change.cpuBrand &&
        (current.selected.cpu?.brand === change.cpuBrand ||
          (current.candidates?.passed.length &&
            current.candidates.passed.every(
              ({ part }) => part.category === "cpu" && part.brand === change.cpuBrand,
            )))
      )
        return;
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
      const survey = {
        ...current.survey,
        budget: change.budget ?? current.survey.budget,
        resolution: change.resolution ?? current.survey.resolution,
      };
      const plan = await source.planConsultation(survey);
      const consultationId = newConsultationId();
      dispatch({
        type: "START",
        survey,
        plan: { ...plan, gpuBudgetLimit: current.plan?.gpuBudgetLimit },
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
  /** 말로 부탁한 부품 탭으로 옮깁니다. 같은 상담의 요청은 서버가 차례로 처리하므로, 뒤이어 보낼 대화보다
   *  후보 조회가 먼저 나가도록 화면을 바로 반영합니다. */
  async function revisit(request: PartRevisit) {
    // 음성은 effect 안에서 말을 보냅니다. 그 effect 가 끝난 뒤라야 화면을 바로 반영할 수 있습니다.
    await Promise.resolve();
    const move = revisitMove(stateRef.current, request);
    if (move?.events.length) flushSync(() => move.events.forEach(dispatch));
    return move;
  }
  async function confirm(acceptConditions = false) {
    if (!quote || saving.current) return "현재 승인할 견적을 확인해 주세요.";
    const requestId = ++requestSequence.current;
    if (!dispatch({ type: "CONFIRM_REQUEST", requestId })) return "현재 견적을 다시 확인해 주세요.";
    saving.current = true;
    try {
      const receipt = await source.confirmQuote({
        quote_id: quote.quote_id,
        version: quote.version,
        acceptConditions,
      });
      await deliver({ type: "CONFIRMED", requestId, receipt });
      return stateRef.current.receipt?.quote.quote_id === quote.quote_id
        ? "견적을 승인했습니다."
        : "현재 견적을 다시 확인해 주세요.";
    } catch (failure) {
      const message =
        failure instanceof Error
          ? failure.message
          : "견적을 저장하지 못했습니다. 다시 시도해 주세요.";
      dispatch({ type: "ERROR", requestId, message });
      return message;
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
  const chips = (showSteps ? state.plan!.steps : []).map((step, index) => {
    const selected = Boolean(state.selected[step]);
    const here = step === category && state.screen === "selection";
    const disabled =
      state.quotePending ||
      (editingDraft
        ? !selected || state.editingCategory === step
        : state.screen !== "selection" ||
          Boolean(state.editingCategory) ||
          (!selected && index !== state.stepIndex));
    return {
      step,
      selected,
      here,
      disabled,
      stale: state.needsReview.includes(step),
      mode: chipMode({ here, disabled, selected }),
    };
  });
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
            {chips.map(({ step, selected, here, stale, disabled, mode }, index) => (
              <button
                type="button"
                key={step}
                className={`${here ? "pc-current" : ""}${selected ? " pc-selected" : ""}${stale ? " pc-stale" : ""}`}
                aria-current={here ? "step" : undefined}
                data-state={mode}
                title={chipHint(mode, CATEGORY_LABELS[step], {
                  screen:
                    state.screen === "selection"
                      ? "selection"
                      : state.screen === "quote"
                        ? "quote"
                        : "other",
                  stale,
                })}
                disabled={disabled}
                onClick={() => {
                  if (editingDraft) void revisit({ category: step, others: [], plain: true });
                  else dispatch({ type: "VISIT_STEP", index });
                }}
              >
                <span>{stale ? "!" : selected ? "✓" : index + 1}</span>
                {CATEGORY_LABELS[step]}
                {stale && <small>다시 확인 필요</small>}
              </button>
            ))}
          </nav>
        )}
        {chips.some((chip) => chip.mode === "done") && (
          <p className="pc-steps-note">
            {editingDraft
              ? "고칠 부품을 누르면 그 부품만 다시 고를 수 있어요. 나머지 구성은 그대로 남아요."
              : "✓ 표시한 부품을 누르면 돌아가서 다시 고를 수 있어요. 처음부터 다시 하지 않아도 되고, 고른 다른 부품은 그대로 남아요."}
          </p>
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
                  구매 이력에서 부품 불러오기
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
                    chooseMode("replacement", undefined, owned);
                  }
                  setHistoryOpen(false);
                }}
              />
            )}
            {state.screen === "type" && <TypeScreen onChoose={(mode) => chooseMode(mode)} />}
            {state.screen === "survey" && startError && <p role="alert">{startError}</p>}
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
                live={!!sessionId}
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
                  {state.conditions.note === UPGRADE_NOTE && state.candidates?.basis === "demo" && (
                    <p className="pc-notice">
                      시연 자료에서는 성능 향상을 확인할 수 없어 교체 대안만 표시해요.
                    </p>
                  )}
                  {category === "gpu" &&
                    sessionId &&
                    officeOnly(request.survey) &&
                    !state.editingCategory && (
                      <div className="pc-notice">
                        <p>
                          외장 GPU를 빼면 내장 그래픽과 영상 출력을 확인하기 위해 CPU부터 다시
                          선택합니다.
                        </p>
                        <button
                          className="pc-button pc-secondary"
                          disabled={starting || replanning || bulk || state.requestId !== null}
                          onClick={() => void start(withIntegrated(request.survey, true))}
                        >
                          내장 그래픽으로 다시 설계
                        </button>
                        {startError && <p role="alert">{startError}</p>}
                      </div>
                    )}
                  <CandidateScreen
                    key={`${category}-${state.conditions.color}-${retry}-${state.plan?.allocations[category]}`}
                    category={category}
                    result={state.candidates}
                    progress={state.progress}
                    pending={state.requestId !== null || (!state.candidates && !state.error)}
                    error={state.error}
                    budget={request.budget}
                    selectedCooler={state.selected.cooler}
                    onRecommend={() => {
                      if (state.error) return state.error;
                      setRevisionError("");
                      bulkActive.current = true;
                      setBulk(true);
                      return "이미 고른 부품은 유지하고 나머지 추천 부품과 최종 조합을 검증하고 있습니다.";
                    }}
                    onChoose={(candidate, allowUnknown, fans) =>
                      dispatch({ type: "SELECT", candidate, allowUnknown, fans })
                    }
                    onRetry={() => {
                      recovering.current = false;
                      setRetry((value) => value + 1);
                    }}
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
                  {state.conditions.note && state.conditions.note !== UPGRADE_NOTE && (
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
                onConfirm={confirm}
                onSaved={() => {
                  if (state.receipt) dispatch({ type: "SHOW_SAVED" });
                }}
              />
            )}
            {(state.screen === "saved" || state.screen === "payment") && state.receipt && (
              <PaymentScreen
                saved={state.screen === "saved"}
                onPayment={() => dispatch({ type: "PAYMENT" })}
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
        revise,
        replanning,
        workspaceCommand,
        revisit,
      )
    : screen;
}
