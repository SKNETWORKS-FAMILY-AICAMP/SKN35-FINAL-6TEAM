/**
 * 화면이 알아듣는 말을 처리합니다. 단추를 눌렀을 때와 같은 화면 동작을 하고 답은 대화 칸에 적습니다.
 * 알아듣지 못한 말은 그대로 상담 서버로 갑니다. 모델을 부르지 않습니다.
 */
import { useCallback, useEffect, useLayoutEffect, useRef, type RefObject } from "react";
import { flushSync } from "react-dom";
import type { ChatMessage } from "../../api/client";
import type { ScreenLine } from "./consultTranscript";
import { designRevision, type DesignRevision } from "./designRevision";
import { quoteIntake, type QuoteIntake } from "./quoteIntake";
import {
  intakeAnswer,
  selectionAnswer,
  settledAnswer,
  startFailed,
  surveyAnswer,
  type Answer,
  type Ask,
  type Heard,
  type Next,
} from "./screenReplies";
import {
  currentCategory,
  isSelectionComplete,
  type ConsultEvent,
  type ConsultState,
} from "./state";
import type { CandidateResult, Category, Survey } from "./types";

/** 상담 서버에 말을 보냅니다. 시연에서는 대화 칸에만 남깁니다. */
export type Recorder = () => Promise<boolean>;

interface Options {
  state: ConsultState;
  stateRef: RefObject<ConsultState>;
  dispatch: (event: ConsultEvent) => void;
  /** 손으로 누른 화면 동작 수. 바뀌면 말로 맡겨 둔 일을 그만둡니다. */
  touched: RefObject<number>;
  /** 대화 칸의 말. 화면이 적은 줄도 들어 있습니다. */
  messages: readonly ChatMessage[];
  say?: (line: ScreenLine) => void;
  draft: Survey | null;
  setDraft: (survey: Survey | null) => void;
  /** 지금 부품에 쓸 수 있는 금액. */
  budget: number;
  starting: boolean;
  /** 실패하면 그 문구를 돌려줍니다. */
  /** 시작하지 않았으면(이미 시작하는 중, 설문 없음) null, 실패하면 error 가 있습니다. */
  start: (spoken?: true) => Promise<{ error?: string } | null>;
  revise: (change: DesignRevision, record: Recorder) => Promise<void>;
  startIntake: (intake: QuoteIntake, record: Recorder) => Promise<void>;
  /** 실제 상담 세션이면 true. 견적 요청은 서버 기록이 먼저입니다. */
  live: boolean;
  retry: () => void;
  retryQuote: () => void;
}

interface Waiting {
  next: Next;
  /** 기다리기 시작한 때의 화면. 그 뒤로 나온 후보와 견적만 봅니다. */
  since: ConsultState;
  touched: number;
  /** 다시 찾아 달라고 해서 기다리는 중. 그 뒤의 실패는 앞과 같은 문구여도 새 실패입니다. */
  again?: true;
}

export function useScreenSpeech(options: Options) {
  const latest = useRef(options);
  useLayoutEffect(() => {
    latest.current = options;
  });
  const waiting = useRef<Waiting | null>(null);
  const asked = useRef<{ ask: Ask; reply: string } | null>(null);
  const recent = useRef<string[]>([]);
  const shown = useRef<{ category: Category; result: CandidateResult } | null>(null);

  function wait(next: Next | null, again?: boolean) {
    const { stateRef, touched } = latest.current;
    waiting.current = next && {
      next,
      since: stateRef.current,
      touched: touched.current,
      ...(again && { again: true as const }),
    };
  }

  function perform(answer: Answer, text?: string) {
    const { dispatch, setDraft, stateRef, retry, retryQuote, say } = latest.current;
    if (answer.draft !== undefined) setDraft(answer.draft);
    answer.events.forEach(dispatch);
    if (answer.again) (isSelectionComplete(stateRef.current) ? retryQuote : retry)();
    if (answer.next !== undefined) wait(answer.next, answer.again);
    if (answer.reply) {
      if (answer.ask) {
        asked.current = { ask: answer.ask, reply: answer.reply };
        if (answer.ask.kind === "pick") recent.current = answer.ask.keys;
      }
      say?.({ text, reply: answer.reply, choices: answer.choices });
    }
    if (answer.start) void begin();
  }

  async function begin() {
    const result = await latest.current.start(true);
    if (!result) return;
    if (result.error === undefined) wait("tell");
    else perform(startFailed(result.error));
  }

  function hear(state: ConsultState): Heard {
    const { messages, budget } = latest.current;
    const last = messages.at(-1);
    const category = currentCategory(state);
    return {
      // "네"나 "3번"은 화면이 물은 것이 대화의 마지막 줄일 때만 그 대답입니다.
      asked:
        asked.current && last?.role === "assistant" && last.content === asked.current.reply
          ? asked.current.ask
          : null,
      recent: recent.current,
      last: messages.findLast((message) => message.role === "assistant")?.content ?? "",
      shown: category && shown.current?.category === category ? shown.current.result : null,
      next: waiting.current?.next ?? null,
      budget,
    };
  }

  // 기다리던 후보나 견적이 나오면 이어서 담거나 알립니다. 그사이 손으로 화면을 움직였으면 그만둡니다.
  const { state } = options;
  useEffect(() => {
    const category = currentCategory(state);
    if (state.candidates && category) shown.current = { category, result: state.candidates };
    else if (shown.current?.category !== category) shown.current = null;
    const job = waiting.current;
    if (!job) return;
    if (job.touched !== latest.current.touched.current) {
      waiting.current = null;
      return;
    }
    // 다시 찾기 시작한 뒤로는 앞의 실패를 지난 일로 봅니다. 같은 문구로 또 실패해도 알립니다.
    const since = job.again && state !== job.since ? { ...job.since, error: null } : job.since;
    const answer = settledAnswer(state, since, job.next, latest.current.budget);
    if (!answer) return;
    waiting.current = null;
    perform(answer);
    // perform 은 latest 만 읽습니다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state]);

  /** 대화 칸에서 보낸 말. 화면이 알아들으면 바로 처리하고, 아니면 record 로 상담 서버에 보냅니다. */
  async function send(text: string, record: Recorder) {
    // 음성은 effect 안에서 말을 보냅니다. 그 effect 가 끝난 뒤라야 화면을 바로 반영할 수 있습니다.
    await Promise.resolve();
    const { stateRef, draft, starting, live, revise, startIntake } = latest.current;
    const state = stateRef.current;
    const editable = ["selection", "budget", "quote"].includes(state.screen) && !state.receipt;
    const change = editable ? designRevision(text) : null;
    if (change) {
      await revise(change, record);
      const now = latest.current.stateRef.current;
      // 다시 설계했으면 추천 제품을 차례로 담은 뒤 견적이 나올 때 알립니다.
      if (now !== state && now.revision) wait("tell");
      return;
    }
    let answer: Answer | null = null;
    if (editable) answer = selectionAnswer(state, text, hear(state));
    else if (state.survey && (state.screen === "survey" || state.screen === "review")) {
      const shownSurvey = (state.screen === "survey" && draft) || state.survey;
      answer = surveyAnswer(state, shownSurvey, text, hear(state).asked, starting);
    } else if (state.screen === "type") {
      const intake = quoteIntake(text);
      // 실제 상담은 서버가 요청을 먼저 기록한 뒤 조건 입력을 엽니다.
      if (intake && live) return startIntake(intake, record);
      if (intake) answer = intakeAnswer(state, intake);
    }
    if (!answer) {
      await record();
      return;
    }
    const decided = answer;
    // 같은 상담의 요청은 서버가 차례로 처리하므로, 뒤이어 보낼 대화보다 후보 조회가 먼저 나가게 합니다.
    flushSync(() => perform(decided, decided.reply ? text : undefined));
    if (!decided.reply) await record();
  }

  /** 말로 맡겨 둔 일이 있는지. 화면 사건에 이 표시를 달면 시연 대화에 같은 알림이 두 번 남지 않습니다. */
  const busy = useCallback(() => waiting.current !== null, []);
  return { send, waiting: busy };
}
