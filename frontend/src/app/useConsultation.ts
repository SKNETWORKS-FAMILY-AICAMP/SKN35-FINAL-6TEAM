import { useEffect, useRef, useState } from "react";
import type { ConnectionState } from "../events/eventStream";
import {
  createApiSource,
  openSession,
  PcConsultRequestError,
  type PcApi,
  type PcCustomerSessionMode,
} from "../features/pc-consult/data/apiSource";
import { initialOfficeState, officeReducer } from "../features/office/officeState";

export function useConsultation(
  mode: PcCustomerSessionMode | null,
  attempt: number,
  onAccessError: (status: 401 | 404) => void,
) {
  const opening = useRef<{
    mode: PcCustomerSessionMode;
    attempt: number;
    request: ReturnType<typeof openSession>;
  } | null>(null);
  const [session, setSession] = useState<{
    id: string;
    api: PcApi;
    office: ReturnType<typeof initialOfficeState>;
  } | null>(null);
  const [failure, setFailure] = useState<Error | null>(null);
  const [connection, setConnection] = useState<ConnectionState>("connecting");
  useEffect(() => {
    if (!mode) {
      opening.current = null;
      setSession(null);
      setFailure(null);
      return;
    }
    let active = true;
    let unsubscribe: (() => void) | undefined;
    setConnection("connecting");
    setFailure(null);
    if (opening.current?.mode !== mode || opening.current.attempt !== attempt) {
      setSession(null);
      opening.current = { mode, attempt, request: openSession(mode) };
    }
    void opening.current.request
      .then(({ session_id: id }) => {
        if (!active) return;
        const api = createApiSource(id, mode === "required", (status) => {
          if (active) onAccessError(status);
        });
        setSession({ id, api, office: initialOfficeState() });
        unsubscribe = api.subscribe(
          (event) =>
            setSession((current) =>
              current && current.id === id
                ? { ...current, office: officeReducer(current.office, event) }
                : current,
            ),
          setConnection,
        );
      })
      .catch((cause: unknown) => {
        if (!active) return;
        opening.current = null;
        setFailure(cause instanceof Error ? cause : new Error("상담 세션을 열지 못했습니다."));
      });
    return () => {
      active = false;
      unsubscribe?.();
    };
  }, [mode, attempt, onAccessError]);
  return {
    session,
    error: failure?.message ?? "",
    loginRequired:
      mode === "required" && failure instanceof PcConsultRequestError && failure.status === 401,
    connection,
  };
}
