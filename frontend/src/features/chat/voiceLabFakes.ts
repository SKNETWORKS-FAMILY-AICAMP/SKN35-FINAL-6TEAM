/**
 * 음성 실험 화면(?voice-lab)용 가짜 부품. 개발 서버에서만 불러옵니다.
 * 가짜 대화 api 는 실제 useChat 에 들어가 실제 대기(pending) 경로를 탑니다.
 * 가짜 받아쓰기·읽기·감지기는 Playwright 가 window.__voiceLab 으로 움직입니다.
 */
import type { ChatMessage } from "../../api/client";
import type { RecognitionCallbacks, SpeakCallbacks, SpeechAdapter } from "./browserSpeech";
import {
  AMBIENT_CANCELLED,
  summarizeAmbient,
  type ActivityDetector,
  type AmbientStats,
  type DetectorOptions,
} from "./micActivity";
import type { ChatApi } from "./useChat";

const SESSION = "voice-lab";

/** 실험용 문장. 실제 상품 정보가 아닙니다. */
export const LAB_REPLIES = {
  short: "실험용 답입니다. 지금 조합이면 게임과 로컬 모델 실습 둘 다 무리 없어요.",
  /** 질문으로 끝나는 답. 질문 뒤의 짧은 답(B4)을 잴 때 씁니다. */
  ask: "실험용 답입니다. 지금 조합으로 견적을 만들까요?",
  long: [
    "실험용 답입니다. 지금 조합이면 게임과 로컬 모델 실습 둘 다 무리 없어요.",
    "그래픽카드 메모리가 16GB 라서 7B 모델 실습까지는 여유가 있어요.",
    "파워는 850W 라 권장 정격보다 넉넉해요.",
    "다만 가격은 테스트 가격이라 구매 전에 판매가를 확인해 주세요.",
  ].join(" "),
} as const;

export type LabReplyLength = keyof typeof LAB_REPLIES;

export interface LabSettings {
  latencyMs: number;
  length: LabReplyLength;
}

export function createLabApi(settings: () => LabSettings): ChatApi {
  const history: ChatMessage[] = [];
  const message = (role: ChatMessage["role"], content: string): ChatMessage => ({
    id: history.length + 1,
    session_id: SESSION,
    role,
    content,
    created_at: new Date().toISOString(),
    quick_replies: [],
    nlu: null,
  });
  return {
    async messages() {
      return [...history];
    },
    async send(text: string) {
      const { latencyMs, length } = settings();
      history.push(message("user", text));
      await new Promise((resolve) => setTimeout(resolve, latencyMs));
      history.push(message("assistant", LAB_REPLIES[length]));
      return [...history];
    },
  };
}

export interface SpokenEntry {
  text: string;
  startedAt: number;
  endedAt: number | null;
  cancelled: boolean;
}

/** 글자당 읽는 시간. 실제보다 빠르게 잡아 시험을 짧게 합니다. */
const FAKE_MS_PER_CHAR = 25;
const FAKE_START_MS = 20;

export interface FakeSpeech extends SpeechAdapter {
  /** 사용자가 이 말을 하고 멈춘 것처럼 확정 결과와 말 끝 신호를 보냅니다. */
  say(text: string): boolean;
  /** 말을 막 시작했지만 아직 받아쓴 글이 없는 것처럼 말소리 신호만 보냅니다. */
  talk(): boolean;
  /** 말하는 중이고 받아쓰는 중인 글(확정 전)만 있는 것처럼 보냅니다. 말 끝은 say 로 냅니다. */
  interim(text: string): boolean;
  /** 일찍 확정(finish)을 몇 번 불렀는지. */
  finished(): number;
  /** 켜면 일찍 확정(finish)해도 잠정 글을 확정 결과로 넘기지 않고 끝 신호만 보냅니다(브라우저가 확정하지 못한 경우). */
  keepInterimOnFinish(value: boolean): void;
  /** 지금 소리가 나는 문장이 있는지. */
  speaking(): boolean;
  spoken: SpokenEntry[];
  /** 끼어들기 B 가 지금 읽는 소리를 줄였는지와, 줄인 횟수. */
  ducks(): { on: boolean; count: number };
}

export function createFakeSpeech(onChange: () => void): FakeSpeech {
  let listener: RecognitionCallbacks | null = null;
  /** 아직 확정하지 않은 글. 일찍 확정(finish)하면 확정 결과로 넘깁니다. */
  let pending = "";
  let finishes = 0;
  let finalizeOnFinish = true;
  const spoken: SpokenEntry[] = [];
  const duckState = { on: false, count: 0 };
  return {
    recognitionSupported: true,
    synthesisSupported: true,
    spoken,
    speaking: () => spoken.some((entry) => entry.endedAt === null),
    voiceLocality: () => "local",
    reset() {},
    listen(callbacks) {
      listener = callbacks;
      pending = "";
      callbacks.ready?.();
      return () => {
        if (listener === callbacks) listener = null;
      };
    },
    // 브라우저처럼 들은 데까지 확정 결과로 넘기고 끝 신호를 보냅니다.
    finish() {
      const current = listener;
      finishes++;
      if (!current) return;
      const text = pending;
      pending = "";
      setTimeout(() => {
        if (listener !== current) return;
        if (text && finalizeOnFinish) current.result(text, "");
        current.activity(false);
        current.ended();
      }, 0);
    },
    finished: () => finishes,
    duck(on) {
      if (on && !duckState.on) duckState.count++;
      duckState.on = on;
    },
    ducks: () => ({ ...duckState }),
    keepInterimOnFinish(value) {
      finalizeOnFinish = !value;
    },
    say(text) {
      const current = listener;
      if (!current) return false;
      pending = "";
      current.activity(true);
      current.result(text, "");
      current.activity(false);
      return true;
    },
    talk() {
      const current = listener;
      if (!current) return false;
      current.activity(true);
      return true;
    },
    interim(text) {
      const current = listener;
      if (!current) return false;
      pending = text;
      current.activity(true);
      current.result("", text);
      return true;
    },
    speak(text: string, callbacks: SpeakCallbacks) {
      let entry: SpokenEntry | null = null;
      let endTimer: ReturnType<typeof setTimeout> | undefined;
      const startTimer = setTimeout(() => {
        entry = { text, startedAt: Date.now(), endedAt: null, cancelled: false };
        spoken.push(entry);
        onChange();
        callbacks.started?.();
        endTimer = setTimeout(
          () => {
            if (!entry) return;
            entry.endedAt = Date.now();
            onChange();
            callbacks.ended();
          },
          [...text].length * FAKE_MS_PER_CHAR,
        );
      }, FAKE_START_MS);
      return () => {
        clearTimeout(startTimer);
        clearTimeout(endTimer);
        if (entry && entry.endedAt === null) {
          entry.cancelled = true;
          entry.endedAt = Date.now();
          onChange();
        }
      };
    },
  };
}

export interface FakeDetector extends ActivityDetector {
  /** 사용자가 끼어들어 말한 것처럼 감지 신호를 보냅니다. */
  userSpeaks(): boolean;
  /** 목소리가 시작되거나 끝난 신호 하나를 보냅니다(말 끝 판정 B4 시험). */
  voice(speaking: boolean): boolean;
  /** 끼어들기 B: 읽는 중 사람 소리가 150ms 이어진 것처럼 소리 줄이기 신호를 보냅니다(false 면 되돌리기). */
  duck(on: boolean): boolean;
  /** B4: 손님 목소리보다 한참 작은 말소리가 들린 것처럼 신호를 보냅니다. 목소리 기준을 켠 감지에서만 받습니다. */
  ambient(): boolean;
  /** B4: 훅이 손님 목소리로 배우라고 한 횟수. */
  learned(): number;
}

export function createFakeDetector(): FakeDetector {
  let listener: ((speaking: boolean, at: number, voiceAt?: number) => void) | null = null;
  let options: DetectorOptions | undefined;
  let learnedCount = 0;
  return {
    supported: true,
    learnVoice() {
      if (listener && options?.voiceFloor) learnedCount++;
    },
    learned: () => learnedCount,
    ambient() {
      const heard = options?.ambient;
      if (!listener || !heard) return false;
      heard(Date.now());
      return true;
    },
    start(onActivity, _context, _failed, startOptions) {
      listener = onActivity;
      options = startOptions;
      return () => {
        if (listener === onActivity) {
          listener = null;
          options = undefined;
        }
      };
    },
    duck(on) {
      const duck = options?.duck;
      if (!listener || !duck) return false;
      const at = Date.now();
      duck(on, at, on ? at - 150 : at);
      return true;
    },
    userSpeaks() {
      if (!listener) return false;
      const at = Date.now();
      listener(true, at);
      listener(false, at + 300);
      return true;
    },
    voice(speaking) {
      if (!listener) return false;
      const at = Date.now();
      listener(speaking, at, at);
      return true;
    },
    // 조용한 방(-62dB 안팎)에 0.6초짜리 말소리 하나가 섞인 소리 크기를 같은 판정기로 셉니다. 실제 시간은 기다리지 않습니다.
    measureAmbient(durationMs) {
      const frames: { at: number; db: number }[] = [];
      for (let at = 0; at <= durationMs; at += 25) {
        const burst = at >= durationMs / 2 && at < durationMs / 2 + 600;
        frames.push({ at, db: burst ? -35 : -62 + ((at / 25) % 3) - 1 });
      }
      let timer: ReturnType<typeof setTimeout> | undefined;
      let fail: ((error: Error) => void) | null = null;
      const result = new Promise<AmbientStats>((resolve, reject) => {
        fail = reject;
        timer = setTimeout(() => resolve(summarizeAmbient(frames)), 50);
      });
      return {
        result,
        cancel() {
          clearTimeout(timer);
          fail?.(new Error(AMBIENT_CANCELLED));
        },
      };
    },
  };
}
