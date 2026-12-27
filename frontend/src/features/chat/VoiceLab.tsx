/**
 * 음성 엔진 실험 화면(개발 서버 전용, ?voice-lab). 백엔드 없이 말 끝 판정 · 즉시 반응 · 문장 단위 읽기 · 끼어들기를 돌려 봅니다.
 * ?voice-lab              진짜 마이크와 브라우저 받아쓰기·읽기, 가짜 대화 서버
 * ?voice-lab&fake-speech  받아쓰기·읽기·감지기까지 가짜(자동 시험용, window.__voiceLab)
 * &fake-check            받아쓴 글 확인(상품 이름)을 가짜로(오공팔공 티아이는 확인 질문)
 * &tts=server              읽기는 서버 음성 경로(/api/pc-consult/sessions/voice-lab/speech)와 실제 오디오로, 실패하면 위 읽기로
 * &real-detector          끼어들기 감지기만 진짜(마이크 소리 크기). 시험은 Chrome 가짜 마이크에 합성 소리 파일을 넣어 돌립니다
 * &voice-debug            실제 말 끝 측정. 끼어들기를 꺼도 감지기를 돌려 목소리 끝 시각을 시간 표에 남깁니다
 * &eot=b                  말 끝 판정 B4. 감지기가 잡은 목소리 끝에서 받아쓰기를 일찍 확정합니다(상담 화면과 같음)
 * &barge=b                끼어들기 B. 읽는 동안에도 받아쓰고, 사람 소리에 읽는 소리를 줄였다가 멈춥니다(상담 화면과 같음)
 */
import { useEffect, useMemo, useReducer, useRef, useState } from "react";
import type { SelectionMap, Survey } from "../pc-consult/types";
import { createBrowserSpeech } from "./browserSpeech";
import { ChatPanel } from "./ChatPanel";
import { createServerSpeech } from "./serverSpeech";
import { TurnTimer, type TurnRecord } from "./turnTiming";
import { useChat } from "./useChat";
import { createMicActivityDetector, type ActivityDetector, type AmbientStats } from "./micActivity";
import type { VoiceEngineOptions } from "./useVoiceConsultation";
import {
  createFakeDetector,
  createFakeSpeech,
  createLabApi,
  type LabReplyLength,
  type LabSettings,
} from "./voiceLabFakes";
import type { CheckOutcome } from "./transcriptCheck";
import { PAGE_VOICE_FLAGS } from "./voiceFlags";

const FAKE = new URLSearchParams(window.location.search).has("fake-speech");
const SERVER_TTS = new URLSearchParams(window.location.search).get("tts") === "server";
/** 받아쓴 글 교정을 가짜로 끼웁니다(보성능 → 고성능, 1초). 끝단 시험용. */
const FAKE_CORRECTION = new URLSearchParams(window.location.search).has("fake-correction");

/** 받아쓴 글 확인을 가짜로 끼웁니다(?fake-check). 상담 서버의 /transcript-check 와 같은 모양을 돌려줍니다.
 * "오공팔공 티아이"는 카탈로그에 없는 번호라 확인 질문, "오공칠공 티아이"는 RTX 5070 Ti 로 연결합니다.
 * "확인 실패"가 든 말은 확인 요청이 실패한 것처럼 받아쓴 글을 그대로 돌려줍니다. */
const FAKE_CHECK = new URLSearchParams(window.location.search).has("fake-check");
const REAL_DETECTOR = new URLSearchParams(window.location.search).has("real-detector");

/** 진짜 감지기를 감싸 시작 시각과 말소리 신호를 남깁니다(시험이 가짜 마이크 소리 파일의 시간표와 견줍니다). */
interface DetectorLog {
  startedAt: number | null;
  events: { speaking: boolean; at: number }[];
  /** 끼어들기 B 의 소리 줄이기(true)와 되돌리기(false) 신호. */
  ducks: { on: boolean; at: number }[];
}

function loggedDetector(log: DetectorLog): ActivityDetector {
  const real = createMicActivityDetector();
  const measureAmbient = real.measureAmbient;
  const meter = real.meter;
  return {
    supported: real.supported,
    lastLoudAt: () => real.lastLoudAt?.() ?? null,
    learnVoice: (since) => real.learnVoice?.(since),
    ...(measureAmbient ? { measureAmbient } : {}),
    // 듣는 중 표시판도 진짜 마이크 소리 크기로 움직입니다(시험이 막대 단계를 봅니다).
    ...(meter ? { meter } : {}),
    start(listener, context, failed, options) {
      log.startedAt = Date.now();
      const duck = options?.duck;
      return real.start(
        (speaking, at, voiceAt) => {
          log.events.push({ speaking, at });
          listener(speaking, at, voiceAt);
        },
        context,
        failed,
        options && {
          ...options,
          ...(duck
            ? {
                duck: (on: boolean, at: number, voiceAt: number) => {
                  log.ducks.push({ on, at });
                  duck(on, at, voiceAt);
                },
              }
            : {}),
        },
      );
    },
  };
}

function fakeChecker(text: string): Promise<CheckOutcome> {
  const outcome = (
    normalized: string,
    confirm: CheckOutcome["confirm"],
    product: string | null,
  ) => ({
    text: normalized,
    confirm,
    mentions: product
      ? [{ heard: product, status: "linked" as const, kind: "gpu", product, candidates: [] }]
      : [],
    normalized,
    llm: "off",
    catalog: "ok",
    serverMs: 2,
    failed: false,
  });
  // "천천히"가 든 말은 확인을 2.5초 끌어, 확인하는 사이에 한 말을 시험합니다.
  const delayMs = text.includes("천천히") ? 2500 : 50;
  return new Promise((resolve) => {
    setTimeout(() => {
      if (text.includes("오공팔공 티아이")) {
        const normalized = text.replace("알티엑스 오공팔공 티아이", "RTX 5080 Ti");
        const heard = "RTX 5080 Ti";
        resolve(
          outcome(
            normalized,
            {
              heard,
              question: `말씀하신 ${heard} 제품은 찾지 못했어요. RTX 5080, RTX 5070 Ti 중에 어느 쪽인가요?`,
              options: ["RTX 5080", "RTX 5070 Ti"].map((label) => ({
                label,
                text: normalized.replace(heard, label),
              })),
            },
            null,
          ),
        );
      } else if (text.includes("확인 실패")) {
        resolve({ ...outcome(text, null, null), llm: "off", catalog: "unknown", failed: true });
      } else if (text.includes("오공칠공 티아이")) {
        resolve(
          outcome(text.replace(/(알티엑스 )?오공칠공 티아이/, "RTX 5070 Ti"), null, "RTX 5070 Ti"),
        );
      } else {
        resolve(outcome(text, null, null));
      }
    }, delayMs);
  });
}

function fakeCorrector(text: string): Promise<string> {
  return new Promise((resolve) => {
    setTimeout(() => resolve(text.replaceAll("보성능", "고성능")), 1000);
  });
}
export const LAB_SPEECH_ENDPOINT = "/api/pc-consult/sessions/voice-lab/speech";
const LATENCIES = [200, 1000, 2000, 4000];

declare global {
  interface Window {
    __voiceLab?: {
      say: (text: string) => boolean;
      /** 말소리 신호만 보냅니다(받아쓴 글은 아직 없음). */
      talk: () => boolean;
      interim: (text: string) => boolean;
      userSpeaks: () => boolean;
      /** 가짜 감지기로 목소리 시작이나 끝 신호 하나를 보냅니다(말 끝 판정 B4 시험). */
      voice: (speaking: boolean) => boolean;
      /** 가짜 받아쓰기에 일찍 확정(finish)을 부른 횟수. */
      finished: () => number;
      /** 켜면 일찍 확정해도 잠정 글을 확정하지 않고 끝 신호만 보냅니다. */
      keepInterimOnFinish: (value: boolean) => void;
      speaking: () => boolean;
      setLatency: (ms: number) => void;
      setLength: (length: LabReplyLength) => void;
      /** 켜면 답을 기다리는 동안 대화 칸을 잠급니다(설계 수정 중 잠김 흉내). */
      setLock: (on: boolean) => void;
      /** 턴마다 서버·브라우저로 읽은 문장 수. */
      readings: () => TurnRecord["reading"][];
      /** &real-detector 일 때 감지기를 켠 시각과 말소리 신호. */
      activity: () => DetectorLog;
      /** 감지기로 주변 소리를 ms 동안 잽니다(&real-detector 면 진짜 마이크). 잴 수 없으면 null. */
      ambient: (ms: number) => Promise<AmbientStats | null>;
      /** 끼어들기 B: 가짜 감지기로 소리 줄이기 신호(사람 소리 150ms)를 보냅니다. false 면 되돌리기. */
      duck: (on: boolean) => boolean;
      /** B4: 가짜 감지기로 먼 주변 말소리 신호를 보냅니다. 목소리 기준을 켠 감지(?barge=b, ?eot=b)에서만 true. */
      ambientTalk: () => boolean;
      /** B4: 훅이 손님 목소리로 배우라고 한 횟수. */
      learned: () => number;
      /** 끼어들기 B: 가짜 읽기가 지금 소리를 줄였는지와 줄인 횟수. */
      ducks: () => { on: boolean; count: number };
    };
  }
}

export default function VoiceLab() {
  const [settings, setSettings] = useState<LabSettings>({ latencyMs: 2000, length: "long" });
  const settingsRef = useRef(settings);
  useEffect(() => {
    settingsRef.current = settings;
  }, [settings]);
  const [, refresh] = useReducer((count: number) => count + 1, 0);
  // 설계 수정처럼 답을 받는 동안 대화 칸이 잠기는 경우를 흉내 냅니다.
  const lockDuringReply = useRef(false);
  const [locked, setLocked] = useState(false);
  const [api] = useState(() => createLabApi(() => settingsRef.current));
  const context = useRef<{ survey: Survey | null; selected: SelectionMap }>({
    survey: null,
    selected: {},
  });
  const { chat, sendChat } = useChat(api, context);
  const [detectorLog] = useState<DetectorLog>(() => ({ startedAt: null, events: [], ducks: [] }));
  const [fakes] = useState(() => {
    if (!FAKE) return null;
    const fakeDetector = REAL_DETECTOR ? null : createFakeDetector();
    return {
      speech: createFakeSpeech(refresh),
      detector: fakeDetector ?? loggedDetector(detectorLog),
      /** 가짜 감지기로 말소리 신호를 한 번 보냅니다. 진짜 감지기일 때는 보낼 곳이 없어 false. */
      userSpeaks: () => fakeDetector?.userSpeaks() ?? false,
      voice: (speaking: boolean) => fakeDetector?.voice(speaking) ?? false,
      duck: (on: boolean) => fakeDetector?.duck(on) ?? false,
      ambientTalk: () => fakeDetector?.ambient() ?? false,
      learned: () => fakeDetector?.learned() ?? 0,
    };
  });
  const engine = useMemo<VoiceEngineOptions>(() => {
    const reading = fakes?.speech ?? createBrowserSpeech();
    const speech = SERVER_TTS
      ? createServerSpeech({ endpoint: LAB_SPEECH_ENDPOINT, fallback: reading })
      : fakes?.speech;
    return {
      bargeIn: true,
      // 실제 말 끝 측정은 상담 화면과 같이 ?voice-debug 일 때만 켭니다(끄면 끼어들기 스위치가 감지기를 멈춥니다).
      measureVoice: PAGE_VOICE_FLAGS.debug,
      eot: PAGE_VOICE_FLAGS.eot,
      barge: PAGE_VOICE_FLAGS.barge,
      timer: new TurnTimer(),
      ...(speech ? { speech } : {}),
      ...(fakes ? { detector: fakes.detector } : {}),
      ...(FAKE_CORRECTION ? { corrector: fakeCorrector } : {}),
      ...(FAKE_CHECK ? { checker: fakeChecker } : {}),
    };
  }, [fakes]);

  useEffect(() => {
    if (!fakes) return;
    window.__voiceLab = {
      say: (text) => fakes.speech.say(text),
      talk: () => fakes.speech.talk(),
      interim: (text) => fakes.speech.interim(text),
      userSpeaks: () => fakes.userSpeaks(),
      voice: (speaking) => fakes.voice(speaking),
      finished: () => fakes.speech.finished(),
      keepInterimOnFinish: (value) => fakes.speech.keepInterimOnFinish(value),
      speaking: () => fakes.speech.speaking(),
      setLatency: (latencyMs) => setSettings((current) => ({ ...current, latencyMs })),
      setLength: (length) => setSettings((current) => ({ ...current, length })),
      setLock: (on) => {
        lockDuringReply.current = on;
      },
      readings: () => engine.timer?.snapshot().map((record) => record.reading) ?? [],
      activity: () => ({
        startedAt: detectorLog.startedAt,
        events: [...detectorLog.events],
        ducks: [...detectorLog.ducks],
      }),
      ambient: (ms) => fakes.detector.measureAmbient?.(ms).result ?? Promise.resolve(null),
      duck: (on) => fakes.duck(on),
      ducks: () => fakes.speech.ducks(),
      ambientTalk: () => fakes.ambientTalk(),
      learned: () => fakes.learned(),
    };
    return () => {
      delete window.__voiceLab;
    };
  }, [detectorLog, engine, fakes]);

  return (
    <main className="voice-lab">
      <header className="voice-lab-head">
        <h1>음성 엔진 실험실</h1>
        <p>
          개발 서버 전용 화면입니다. 대화 서버는 가짜이고 답은 실험용 문장입니다.
          {FAKE ? " 받아쓰기와 읽기도 가짜입니다." : " 마이크와 읽기는 이 브라우저 것을 씁니다."}
          {SERVER_TTS && " 읽기는 서버 음성 경로를 먼저 씁니다."}
        </p>
        <div className="voice-lab-controls">
          <label>
            답 지연
            <select
              value={settings.latencyMs}
              onChange={(event) =>
                setSettings((current) => ({ ...current, latencyMs: Number(event.target.value) }))
              }
            >
              {LATENCIES.map((ms) => (
                <option key={ms} value={ms}>
                  {ms}ms
                </option>
              ))}
            </select>
          </label>
          <label>
            답 길이
            <select
              value={settings.length}
              onChange={(event) =>
                setSettings((current) => ({
                  ...current,
                  length: event.target.value as LabReplyLength,
                }))
              }
            >
              <option value="short">한 문장</option>
              <option value="long">네 문장</option>
              <option value="ask">질문으로 끝남</option>
            </select>
          </label>
        </div>
      </header>
      <ChatPanel
        state={chat}
        disabled={locked}
        onSend={async (text) => {
          if (lockDuringReply.current) setLocked(true);
          try {
            await sendChat(text);
          } finally {
            setLocked(false);
          }
        }}
        voiceEngine={engine}
        showTimings
      />
      {fakes && (
        <ol className="voice-lab-spoken" data-testid="voice-lab-spoken">
          {fakes.speech.spoken.map((entry, index) => (
            <li
              key={index}
              data-cancelled={entry.cancelled || undefined}
              data-ended={entry.endedAt !== null || undefined}
            >
              {entry.text}
            </li>
          ))}
        </ol>
      )}
    </main>
  );
}
