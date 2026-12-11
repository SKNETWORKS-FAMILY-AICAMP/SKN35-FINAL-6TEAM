/** ?voice-debug 에서만 보이는 턴 시간 표. 숫자만 보여 주고 받아쓴 글은 보여 주지 않습니다. */
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { AMBIENT_CANCELLED, AMBIENT_MS, type AmbientRun, type AmbientStats } from "./micActivity";
import {
  SLOW_ENDPOINT_MS,
  summarize,
  voiceChecks,
  type TurnRecord,
  type TurnTimer,
} from "./turnTiming";

const RULE_LABEL: Record<string, string> = {
  final: "끝맺음",
  continuation: "이어짐",
  filler: "채움말",
  short: "짧은 말",
  default: "기본",
  answer: "짧은 답",
};

function ms(value: number | null | undefined) {
  return value === null || value === undefined ? "-" : `${value}`;
}

/** 끼어든 턴: 목소리부터 읽기 멈춤까지(ms), 멈춘 사정, 넘겨받은 첫머리 글자 수. */
function bargeDetail(record: TurnRecord) {
  const { bargeVoice, bargeStop } = record.marks;
  const stop =
    bargeVoice !== undefined && bargeStop !== undefined
      ? ` 멈춤 ${Math.round(bargeStop - bargeVoice)}`
      : "";
  const barge = record.barge;
  if (!barge) return stop;
  return `${stop}${barge.trigger === "text" ? "(다른 말)" : ""}${barge.ducked ? "(소리 줄임)" : ""}${
    barge.carried > 0 ? ` 첫머리 ${barge.carried}자` : ""
  }`;
}

/** 주변 소리 재기 한 번의 결과 줄. 소리 크기는 dBFS(0 이 가장 큼)입니다. */
function ambientLine(stats: AmbientStats, count: number) {
  return (
    `주변 소리 ${count}번째(${stats.seconds}초): 바닥 ${ms(stats.floorDb)}dB · 가운데 ${ms(stats.medianDb)} · ` +
    `90% ${ms(stats.p90Db)} · 말소리 문턱 ${ms(stats.thresholdDb)} · ` +
    `말하지 않았는데 말소리로 잡힘 ${stats.starts}번(${(stats.speechMs / 1000).toFixed(1)}초)`
  );
}

/**
 * eot 는 이 화면에서 도는 말 끝 판정 방식입니다(?eot=b 면 b). 내보내기에 같이 남겨 두 방식을 견줍니다.
 * measureAmbient 가 있으면 '주변 소리 재기' 단추를 띄웁니다(실측 대본의 가만히 30초).
 */
export function VoiceTimingPanel({
  timer,
  eot = "a",
  barge = "a",
  measureAmbient = null,
}: {
  timer: TurnTimer;
  eot?: "a" | "b";
  /** 끼어들기 방식(?barge=b 면 b). 내보내기에 같이 남깁니다. */
  barge?: "a" | "b";
  measureAmbient?: ((durationMs: number) => AmbientRun) | null;
}) {
  const records = useSyncExternalStore(timer.subscribe, timer.snapshot, timer.snapshot);
  const rows = summarize(records);
  const checks = voiceChecks(records);
  const recent = records.slice(-5).reverse();
  const ambient = timer.ambient();
  const lastAmbient = ambient.at(-1);
  /** 손님 목소리보다 한참 작은 말소리로 보고 말로 치지 않은 횟수(B4). */
  const ambientTalk = timer.ambientTalk();
  /** 재는 중이면 남은 초, 아니면 null. */
  const [ambientLeft, setAmbientLeft] = useState<number | null>(null);
  const [ambientError, setAmbientError] = useState<string | null>(null);
  const ambientRun = useRef<AmbientRun | null>(null);
  useEffect(() => () => ambientRun.current?.cancel(), []);

  function toggleAmbient() {
    if (!measureAmbient) return;
    if (ambientRun.current) {
      ambientRun.current.cancel();
      return;
    }
    setAmbientError(null);
    const run = measureAmbient(AMBIENT_MS);
    ambientRun.current = run;
    const startedAt = Date.now();
    const left = () => Math.max(0, Math.ceil((AMBIENT_MS - (Date.now() - startedAt)) / 1000));
    setAmbientLeft(left());
    const tick = setInterval(() => setAmbientLeft(left()), 500);
    run.result
      .then((stats) => timer.addAmbient(stats))
      .catch((error: unknown) => {
        const message = error instanceof Error ? error.message : String(error);
        if (message !== AMBIENT_CANCELLED) setAmbientError(message);
      })
      .finally(() => {
        clearInterval(tick);
        if (ambientRun.current === run) ambientRun.current = null;
        setAmbientLeft(null);
      });
  }

  function download() {
    const blob = new Blob([timer.exportJson({ userAgent: navigator.userAgent, eot, barge })], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `voice-timing-${records.length}turns.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  }

  return (
    <section className="voice-timing" aria-label="음성 턴 시간 기록" data-testid="voice-timing">
      <div className="voice-timing-head">
        <h3>
          턴 시간 기록 (ms, 최근 {records.length}턴{eot === "b" ? ", 말 끝 판정 B4" : ""}
          {barge === "b" ? ", 끼어들기 B" : ""})
        </h3>
        <div>
          <button type="button" onClick={download} data-testid="voice-timing-export">
            JSON 내보내기
          </button>
          <button type="button" onClick={() => timer.clear()}>
            비우기
          </button>
          {measureAmbient && (
            <button
              type="button"
              onClick={toggleAmbient}
              aria-pressed={ambientLeft !== null}
              data-testid="voice-ambient-start"
            >
              {ambientLeft === null
                ? `주변 소리 재기(${AMBIENT_MS / 1000}초)`
                : `재는 중 ${ambientLeft}초 · 멈추기`}
            </button>
          )}
        </div>
      </div>
      {(ambientLeft !== null || ambientError !== null || lastAmbient !== undefined) && (
        <p className="voice-timing-checks" data-testid="voice-ambient">
          {ambientLeft !== null
            ? `주변 소리를 재는 중입니다. ${ambientLeft}초 동안 말하지 마세요.`
            : ambientError !== null
              ? `주변 소리를 재지 못했습니다. ${ambientError}`
              : lastAmbient && ambientLine(lastAmbient, ambient.length)}
        </p>
      )}
      {ambientTalk > 0 && (
        <p className="voice-timing-checks" data-testid="voice-ambient-talk">
          손님 목소리보다 작은 주변 말소리 {ambientTalk}번(말로 치지 않음)
        </p>
      )}
      <table>
        <thead>
          <tr>
            <th scope="col">구간</th>
            <th scope="col">n</th>
            <th scope="col">p50</th>
            <th scope="col">p90</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} data-interval={row.key}>
              <th scope="row">{row.label}</th>
              <td>{row.n}</td>
              <td>{ms(row.p50)}</td>
              <td>{ms(row.p90)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="voice-timing-checks" data-testid="voice-timing-checks">
        실제 말 끝을 잰 턴 {checks.measured} · 끊김 의심 {checks.cutoffSuspected}
        {checks.cutoffDuringAudio > 0 ? ` (상담원 소리가 난 뒤 ${checks.cutoffDuringAudio})` : ""}
        {` · 판정 늦음(${SLOW_ENDPOINT_MS / 1000}초 넘게) ${checks.slowEndpoint}`}
        {eot === "b" || checks.flushed > 0
          ? ` · 일찍 확정 ${checks.flushed} (주변 소리 상한 ${checks.flushStall}, 잠정 글 ${checks.flushInterim})`
          : ""}
      </p>
      {recent.length > 0 && (
        <ol className="voice-timing-recent">
          {recent.map((record) => {
            const { endpoint, firstAudio, firstContentAudio, voiceEnd, voiceAfterEndpoint } =
              record.marks;
            const since = (at: number | undefined) =>
              endpoint !== undefined && at !== undefined ? Math.round(at - endpoint) : null;
            return (
              <li key={record.turnId}>
                {record.turnId}번 {record.source === "voice" ? "음성" : "글"}
                {record.endpointRule
                  ? ` · ${RULE_LABEL[record.endpointRule]} ${ms(record.endpointDelayMs)}`
                  : ""}
                {voiceEnd !== undefined && endpoint !== undefined
                  ? ` · 실제 말 끝 대기 ${Math.round(endpoint - voiceEnd)}`
                  : ""}
                {voiceAfterEndpoint !== undefined ? " · 끊김 의심" : ""}
                {record.flush
                  ? ` · 일찍 확정${record.flush.trigger === "stall" ? "(주변 소리 상한)" : ""}${
                      record.flush.interim ? "(잠정 글)" : ""
                    }`
                  : ""}
                {` · 첫 소리 ${ms(since(firstAudio))} · 내용 ${ms(since(firstContentAudio))}`}
                {record.ack ? " · 즉시 반응" : ""}
                {record.bargeIn ? ` · 끼어듦${bargeDetail(record)}` : ""}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
