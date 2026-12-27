import { consultationApi as api } from "../../../api/customerSession";
import type { components } from "../../../api/pcSchema";
import type { AgentEvent, ChatMessage } from "../../../api/client";
import type { ConnectionState } from "../../../events/eventStream";
import type { ConsultDataSource } from "./ConsultDataSource";
import type { CandidateRequest, SelectionMap, Survey } from "../types";
import { cpuCandidates } from "../designRevision";

const route = "/api/pc-consult/sessions/{session_id}" as const;

export type PcCustomerSessionMode = components["schemas"]["PcCustomerSessionMode"];

export class PcConsultRequestError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

type ApiCall<T> = Promise<{ data?: T; error?: unknown; response: Response }>;
type AccessErrorHandler = (status: 401 | 404) => void;

async function readResult<T>(call: ApiCall<T>, onAccessError?: AccessErrorHandler): Promise<T> {
  const { data, error, response } = await call;
  if (response.ok && data !== undefined) return data;
  if (response.status === 401 || response.status === 404) onAccessError?.(response.status);
  const detail = error && typeof error === "object" && "detail" in error ? error.detail : null;
  throw new PcConsultRequestError(
    response.status,
    typeof detail === "string"
      ? detail
      : `상담 서버가 요청을 처리하지 못했습니다 (HTTP ${response.status}).`,
  );
}

export function openSession(mode: PcCustomerSessionMode) {
  return readResult(
    api.POST("/api/pc-consult/sessions", {
      params: { header: { "X-Buildwise-Customer-Session": mode } },
    }),
  );
}

function surveyBody(survey: Survey): components["schemas"]["Survey"] {
  return {
    ...survey,
    owned: Object.fromEntries(
      Object.values(survey.owned).map((owned) => [
        owned.category,
        {
          category: owned.category,
          name: owned.name,
          part_id: owned.part?.part_id ?? owned.part_id ?? null,
        },
      ]),
    ),
  };
}

function selectionIds(selected: SelectionMap) {
  return Object.fromEntries(
    Object.entries(selected).map(([category, part]) => [category, part.part_id]),
  );
}

function coolingBody(selected: SelectionMap) {
  const cooling = selected.cooler?.cooling;
  return cooling
    ? {
        cooling: {
          mode: cooling.mode,
          fans: cooling.fans.map(({ part, quantity }) => ({ part_id: part.part_id, quantity })),
        },
      }
    : {};
}

function candidateBody(input: CandidateRequest) {
  const { category, budget, color, note, requestedDiscountPercent } = input;
  return {
    category,
    budget,
    color,
    note,
    requestedDiscountPercent,
    ...coolingBody(input.selected),
    selected: selectionIds(input.selected),
    survey: surveyBody(input.survey),
  };
}

export function createApiSource(
  sessionId: string,
  signedIn = false,
  onAccessError?: AccessErrorHandler,
) {
  const result = <T>(call: ApiCall<T>) => readResult(call, signedIn ? onAccessError : undefined);
  const params = { path: { session_id: sessionId } };
  const toMessage = (row: components["schemas"]["MessageOut"]): ChatMessage => ({
    ...row,
    session_id: sessionId,
    quick_replies: [],
    nlu: null,
  });
  const source: ConsultDataSource = {
    searchParts: (category, query) =>
      result(api.GET(`${route}/parts`, { params: { ...params, query: { category, query } } })),
    planConsultation: (survey) =>
      result(api.POST(`${route}/plan`, { params, body: { survey: surveyBody(survey) } })),
    async getCandidates(input) {
      const resultList = await result(
        api.POST(`${route}/candidates`, { params, body: candidateBody(input) }),
      );
      return input.category === "cpu" ? cpuCandidates(resultList, input.cpuBrand) : resultList;
    },
    validate: (survey, selected) =>
      result(
        api.POST(`${route}/validations`, {
          params,
          body: {
            survey: surveyBody(survey),
            selected: selectionIds(selected),
            ...coolingBody(selected),
          },
        }),
      ),
    rebalance: (input, amount) =>
      result(api.POST(`${route}/rebalance`, { params, body: { ...candidateBody(input), amount } })),
    createQuote: ({ version, survey, selected }) =>
      result(
        api.POST(`${route}/quotes`, {
          params,
          body: {
            version,
            survey: surveyBody(survey),
            selected: selectionIds(selected),
            ...coolingBody(selected),
          },
        }),
      ),
    confirmQuote: ({ quote_id, version, acceptConditions }) =>
      result(
        api.POST(`${route}/quotes/{version}/confirm`, {
          params: { path: { ...params.path, version } },
          body: { quote_id, accept_conditions: acceptConditions },
        }),
      ),
  };
  source.complete = async () => {
    const { response } = await api.POST(`${route}/complete`, { params });
    // 서버에서 이미 사라진 상담이면 새 상담으로 넘어가면 됩니다.
    if (!response.ok && response.status !== 404)
      throw new PcConsultRequestError(
        response.status,
        "상담을 끝내지 못했습니다. 다시 시도해 주세요.",
      );
  };
  if (signedIn) {
    source.purchase = (quote_id) =>
      result(api.POST(`${route}/purchases`, { params, body: { quote_id } }));
    source.purchases = (offset, limit) =>
      result(
        api.GET("/api/pc-consult/purchases", {
          params: { query: { offset, limit } },
          cache: "no-store",
        }),
      );
  }
  return {
    ...source,
    async messages() {
      return (await result(api.GET(`${route}/messages`, { params }))).map(toMessage);
    },
    async send(
      text: string,
      survey: Survey | null,
      selected: SelectionMap,
      onRecommendation?: () => void,
    ) {
      const reply = await result(
        api.POST(`${route}/messages`, {
          params,
          body: {
            text,
            survey: survey ? surveyBody(survey) : undefined,
            selected: selectionIds(selected),
            ...coolingBody(selected),
          },
        }),
      );
      if (reply.action === "apply_recommended_build") onRecommendation?.();
      return reply.messages.map(toMessage);
    },
    subscribe(onEvent: (event: AgentEvent) => void, onState: (state: ConnectionState) => void) {
      const events = new EventSource(
        "/api/pc-consult/sessions/" + encodeURIComponent(sessionId) + "/events/stream?after=0",
      );
      onState("connecting");
      events.onopen = () => onState("open");
      events.onmessage = ({ data }) => onEvent(JSON.parse(data) as AgentEvent);
      events.onerror = () =>
        onState(events.readyState === EventSource.CLOSED ? "closed" : "reconnecting");
      return () => events.close();
    },
  };
}
export type PcApi = ReturnType<typeof createApiSource>;
