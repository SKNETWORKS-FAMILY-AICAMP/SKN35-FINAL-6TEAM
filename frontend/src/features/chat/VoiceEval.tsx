/**
 * 음성 측정 화면(개발 서버 전용, ?voice-eval). 사람이 시험 문장을 실제 마이크로 읽고,
 * 브라우저 받아쓰기 결과와 상품 이름 확인(/transcript-check) 결과를 모아 내보냅니다.
 * 소리는 저장하지 않습니다. 받아쓴 글은 '내보내기'를 누를 때만 이 PC 에 파일로 받습니다.
 * &bias 를 붙이면 Chrome 의 어휘 힌트(SpeechRecognition.phrases)를 켜 봅니다(지원하는 Chrome 만).
 */
import { useEffect, useRef, useState } from "react";
import { VOICE_EVAL_PROMPTS } from "./voiceEvalPrompts";

interface EvalAlternative {
  transcript: string;
  confidence: number;
}
interface EvalResult {
  isFinal: boolean;
  0: EvalAlternative;
}
interface EvalRecognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  phrases?: unknown[];
  onresult: ((event: { results: ArrayLike<EvalResult> }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  onspeechend: (() => void) | null;
  start(): void;
  abort(): void;
}
type EvalWindow = Window & {
  SpeechRecognition?: new () => EvalRecognition;
  webkitSpeechRecognition?: new () => EvalRecognition;
  SpeechRecognitionPhrase?: new (phrase: string, boost?: number) => unknown;
};

interface Row {
  id: string;
  source: string;
  text: string;
  confidence: number | null;
  /** 말이 끝났다고 브라우저가 알린 뒤 확정 글이 오기까지(ms). */
  speechEndToFinalMs: number | null;
  /** 확정 글을 확인 경로에 보내고 받기까지(ms, 오가는 시간 포함). */
  checkMs: number | null;
  sent: string | null;
  confirm: boolean;
  statuses: string[];
  products: string[];
  error: string | null;
}

const BIAS = new URLSearchParams(window.location.search).has("bias");
/** 어휘 힌트로 넣는 표기. 상품 목록이 아니라 받아쓰기가 자주 틀리는 이름·약어입니다. */
const PHRASES = [
  "RTX",
  "GTX",
  "RX",
  "Ti",
  "SUPER",
  "XT",
  "XTX",
  "X3D",
  "라이젠",
  "코어 울트라",
  "지포스",
  "라데온",
  "DDR5",
  "NVMe",
  "M.2",
];

function recognitionCtor(): (new () => EvalRecognition) | undefined {
  const browser = window as EvalWindow;
  return browser.SpeechRecognition ?? browser.webkitSpeechRecognition;
}

export default function VoiceEval() {
  const [session, setSession] = useState<string | null>(null);
  const [sessionError, setSessionError] = useState<string | null>(null);
  const [index, setIndex] = useState(0);
  const [rows, setRows] = useState<Row[]>([]);
  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState("");
  const recognition = useRef<EvalRecognition | null>(null);
  const biasSupported =
    typeof (window as EvalWindow).SpeechRecognitionPhrase === "function" && BIAS;
  const source = BIAS
    ? biasSupported
      ? "real-webspeech-bias"
      : "real-webspeech-bias-unsupported"
    : "real-webspeech";
  const prompt = VOICE_EVAL_PROMPTS[index];

  useEffect(() => {
    let live = true;
    void fetch("/api/pc-consult/sessions", { method: "POST", credentials: "same-origin" })
      .then(async (response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const body = (await response.json()) as { session_id: string };
        if (live) setSession(body.session_id);
      })
      .catch((error: unknown) => {
        if (live)
          setSessionError(
            `상담 서버에 연결하지 못했어요(${String(error)}). 백엔드를 켰는지 확인해 주세요.`,
          );
      });
    return () => {
      live = false;
      recognition.current?.abort();
    };
  }, []);

  async function check(
    text: string,
  ): Promise<Omit<Row, "id" | "source" | "text" | "confidence" | "speechEndToFinalMs" | "error">> {
    const started = performance.now();
    try {
      const response = await fetch(
        `/api/pc-consult/sessions/${encodeURIComponent(session ?? "")}/transcript-check`,
        {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text }),
        },
      );
      const body = (await response.json()) as {
        text: string;
        confirm: unknown;
        mentions: { status: string; product: string | null }[];
      };
      return {
        checkMs: Math.round(performance.now() - started),
        sent: body.text,
        confirm: body.confirm !== null,
        statuses: body.mentions.map((m) => m.status),
        products: body.mentions.flatMap((m) => (m.product ? [m.product] : [])),
      };
    } catch {
      return { checkMs: null, sent: null, confirm: false, statuses: [], products: [] };
    }
  }

  function listen() {
    const Ctor = recognitionCtor();
    if (!Ctor || !prompt || listening) return;
    const rec = new Ctor();
    rec.lang = "ko-KR";
    rec.continuous = false;
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    const Phrase = (window as EvalWindow).SpeechRecognitionPhrase;
    if (biasSupported && Phrase) rec.phrases = PHRASES.map((phrase) => new Phrase(phrase, 3));
    let speechEnd: number | null = null;
    let done = false;
    const finish = (row: Omit<Row, "checkMs" | "sent" | "confirm" | "statuses" | "products">) => {
      if (done) return;
      done = true;
      setListening(false);
      setInterim("");
      const record = (extra: Partial<Row>) =>
        setRows((current) => [
          ...current.filter((item) => item.id !== row.id),
          {
            checkMs: null,
            sent: null,
            confirm: false,
            statuses: [],
            products: [],
            ...row,
            ...extra,
          },
        ]);
      if (!row.text) {
        record({});
        return;
      }
      void check(row.text).then(record);
    };
    rec.onspeechend = () => {
      speechEnd = performance.now();
    };
    rec.onresult = (event) => {
      const results = Array.from(event.results);
      const finals = results.filter((result) => result.isFinal);
      setInterim(results.map((result) => result[0].transcript).join(""));
      if (finals.length) {
        const text = finals
          .map((result) => result[0].transcript)
          .join(" ")
          .trim();
        const confidence = finals[finals.length - 1][0].confidence;
        finish({
          id: prompt.id,
          source,
          text,
          confidence:
            Number.isFinite(confidence) && confidence > 0 ? Number(confidence.toFixed(3)) : null,
          speechEndToFinalMs: speechEnd === null ? null : Math.round(performance.now() - speechEnd),
          error: null,
        });
      }
    };
    rec.onerror = (event) =>
      finish({
        id: prompt.id,
        source,
        text: "",
        confidence: null,
        speechEndToFinalMs: null,
        error: event.error,
      });
    rec.onend = () =>
      finish({
        id: prompt.id,
        source,
        text: "",
        confidence: null,
        speechEndToFinalMs: null,
        error: "no-result",
      });
    recognition.current = rec;
    setListening(true);
    rec.start();
  }

  function download() {
    const lines = rows.map((row) => JSON.stringify(row)).join("\n") + "\n";
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([lines], { type: "application/x-ndjson" }));
    link.download = `voice-eval-${source}-${new Date().toISOString().slice(0, 10)}.jsonl`;
    link.click();
    URL.revokeObjectURL(link.href);
  }

  const done = rows.find((row) => row.id === prompt?.id);
  const supported = recognitionCtor() !== undefined;

  return (
    <main style={{ maxWidth: 760, margin: "0 auto", padding: "32px 16px", lineHeight: 1.6 }}>
      <h1 style={{ fontSize: 24, marginBottom: 4 }}>음성 측정</h1>
      <p style={{ marginTop: 0, color: "#555" }}>
        문장을 평소 말투로 읽어 주세요. 모델 번호는 편한 대로 읽으면 됩니다(오공칠공, 오천칠십 등).
        소리는 저장하지 않고, 받아쓴 글은 내보내기를 누를 때만 이 PC 에 파일로 받습니다.
      </p>
      <p data-testid="voice-eval-mode" style={{ color: "#555" }}>
        받아쓰기: Chrome 브라우저 받아쓰기 · 어휘 힌트:{" "}
        {BIAS ? (biasSupported ? "켬" : "켬(이 Chrome 은 지원 안 함)") : "끔"}
      </p>
      {!supported && (
        <p role="alert">이 브라우저는 받아쓰기를 지원하지 않아요. Chrome 으로 열어 주세요.</p>
      )}
      {sessionError && <p role="alert">{sessionError}</p>}
      {prompt ? (
        <section
          style={{ border: "1px solid #ddd", borderRadius: 12, padding: 20, margin: "20px 0" }}
          data-testid="voice-eval-card"
        >
          <p style={{ margin: 0, color: "#777" }}>
            {index + 1} / {VOICE_EVAL_PROMPTS.length} · {prompt.id}
          </p>
          <p
            style={{ fontSize: 26, fontWeight: 600, margin: "8px 0 16px" }}
            data-testid="voice-eval-prompt"
          >
            {prompt.text}
          </p>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button type="button" onClick={listen} disabled={!session || listening || !supported}>
              {listening ? "듣는 중…" : done ? "다시 읽기" : "읽기 시작"}
            </button>
            <button
              type="button"
              onClick={() => setIndex((i) => Math.max(0, i - 1))}
              disabled={index === 0 || listening}
            >
              이전
            </button>
            <button
              type="button"
              onClick={() => setIndex((i) => Math.min(VOICE_EVAL_PROMPTS.length - 1, i + 1))}
              disabled={listening || index === VOICE_EVAL_PROMPTS.length - 1}
            >
              {done ? "다음" : "건너뛰기"}
            </button>
          </div>
          {listening && <p style={{ color: "#555" }}>{interim || "…"}</p>}
          {done && (
            <dl style={{ marginTop: 16 }} data-testid="voice-eval-result">
              <dt>받아쓴 글</dt>
              <dd>{done.text || `(없음: ${done.error ?? ""})`}</dd>
              <dt>상담으로 보낼 글</dt>
              <dd>{done.sent ?? "-"}</dd>
              <dt>확인</dt>
              <dd>
                {done.confirm ? "확인 질문" : "바로 보냄"} ·{" "}
                {done.statuses.join(", ") || "상품 언급 없음"}
                {done.products.length ? ` · ${done.products.join(", ")}` : ""}
              </dd>
              <dt>시간</dt>
              <dd>
                말 끝 → 확정 {done.speechEndToFinalMs ?? "-"}ms · 확인 {done.checkMs ?? "-"}ms ·
                신뢰도 {done.confidence ?? "-"}
              </dd>
            </dl>
          )}
        </section>
      ) : null}
      <p>
        읽은 문장 {rows.length}개{" "}
        <button
          type="button"
          onClick={download}
          disabled={!rows.length}
          data-testid="voice-eval-export"
        >
          내보내기
        </button>
      </p>
    </main>
  );
}
