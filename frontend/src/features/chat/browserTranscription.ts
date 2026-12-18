import type { RecognitionCallbacks, SpeechAdapter } from "./browserSpeech";
import {
  MAX_RECORDING_MS,
  TranscriptionCancelled,
  TranscriptionError,
  type Transcriber,
} from "./serverTranscription";

/**
 * 누르고 말하기를 브라우저 받아쓰기로 합니다(서버 받아쓰기가 꺼져 있을 때). 누른 동안만 받아쓰고, 다시 누르면 들은 데까지를
 * 보냅니다. 말이 끝났는지는 사람이 정하므로 주변 말소리가 말 끝 판정을 늦추거나 자르지 못합니다. 소리는 남기지 않습니다.
 */

/** 보내기를 누른 뒤 브라우저가 들은 데까지 확정해 줄 때까지 기다리는 최대 시간. 넘으면 잠정 글까지 보냅니다. */
export const BROWSER_TALK_FINISH_MS = 1500;
/** 마이크가 열리기를 기다리는 최대 시간. */
export const BROWSER_TALK_START_MS = 8000;
/** 누르는 동안 받아쓰기가 스스로 끝나면 다시 켭니다(Chrome 은 조용하면 끊습니다). 한 번 누르는 사이의 상한. */
export const BROWSER_TALK_RESTARTS = 5;
const OPEN_FAILED = "마이크를 열지 못했습니다. 브라우저 권한을 확인해 주세요.";

interface Take {
  stop: () => void;
  /** 앞서 끝난 받아쓰기에서 들은 글. */
  base: string;
  finalText: string;
  interimText: string;
  restarts: number;
  finishing: boolean;
  /** 받아쓰기가 끝났고 다시 켜지 않습니다(상한, 오류). 보내기는 끝 신호를 기다리지 않습니다. */
  closed: boolean;
  error: string | null;
  autoStop: ReturnType<typeof setTimeout> | undefined;
  /** 보내기를 누른 뒤 끝 신호를 기다리는 쪽. */
  done: (() => void) | null;
  /** 마이크가 열리기를 기다리는 쪽. */
  opened: { resolve: () => void; reject: (cause: Error) => void } | null;
}

const join = (...parts: string[]) =>
  parts
    .map((part) => part.trim())
    .filter(Boolean)
    .join(" ");

export function createBrowserTranscriber(adapter: SpeechAdapter): Transcriber {
  let take: Take | null = null;

  function open(current: Take, onAutoStop: () => void) {
    const callbacks: RecognitionCallbacks = {
      result: (finalText, interimText) => {
        if (take !== current) return;
        current.finalText = finalText;
        current.interimText = interimText;
      },
      activity: () => {},
      ready: () => {
        if (take !== current || !current.opened) return;
        const { resolve } = current.opened;
        current.opened = null;
        resolve();
      },
      ended: () => restartOrFinish(current, onAutoStop),
      interrupted: () => restartOrFinish(current, onAutoStop),
      failed: (reason, retryable) => {
        if (take !== current) return;
        if (current.opened) {
          const { reject } = current.opened;
          current.opened = null;
          release(current);
          reject(new TranscriptionError(reason));
          return;
        }
        if (retryable) {
          restartOrFinish(current, onAutoStop);
          return;
        }
        current.error = reason;
        current.closed = true;
        if (current.finishing) current.done?.();
        else onAutoStop();
      },
    };
    current.stop = adapter.listen(callbacks);
  }

  /** 받아쓰기가 끝났을 때: 보내는 중이면 기다리던 쪽을 깨우고, 아니면 들은 글을 모아 두고 다시 켭니다. */
  function restartOrFinish(current: Take, onAutoStop: () => void) {
    if (take !== current) return;
    if (current.finishing) {
      current.done?.();
      return;
    }
    current.base = join(current.base, current.finalText, current.interimText);
    current.finalText = "";
    current.interimText = "";
    if (current.restarts >= BROWSER_TALK_RESTARTS) {
      current.closed = true;
      // 마이크가 열리기 전에 상한에 닿았으면 들은 것이 없으므로 열지 못한 것으로 한 번만 알립니다.
      if (current.opened) {
        const { reject } = current.opened;
        current.opened = null;
        release(current);
        reject(new TranscriptionError(OPEN_FAILED));
        return;
      }
      onAutoStop();
      return;
    }
    current.restarts += 1;
    current.stop();
    open(current, onAutoStop);
  }

  function release(current: Take) {
    clearTimeout(current.autoStop);
    current.stop();
    if (take === current) take = null;
  }

  return {
    supported: adapter.recognitionSupported,
    start(onAutoStop) {
      if (take) {
        const old = take;
        old.opened?.reject(new TranscriptionCancelled());
        release(old);
      }
      if (!adapter.recognitionSupported)
        return Promise.reject(
          new TranscriptionError("이 브라우저는 음성 받아쓰기를 지원하지 않습니다."),
        );
      const current: Take = {
        stop: () => {},
        base: "",
        finalText: "",
        interimText: "",
        restarts: 0,
        finishing: false,
        closed: false,
        error: null,
        autoStop: undefined,
        done: null,
        opened: null,
      };
      take = current;
      return new Promise<void>((resolve, reject) => {
        const timer = setTimeout(() => {
          if (!current.opened) return;
          current.opened = null;
          release(current);
          reject(new TranscriptionError(OPEN_FAILED));
        }, BROWSER_TALK_START_MS);
        current.opened = {
          resolve: () => {
            clearTimeout(timer);
            current.autoStop = setTimeout(onAutoStop, MAX_RECORDING_MS);
            resolve();
          },
          reject: (cause) => {
            clearTimeout(timer);
            reject(cause);
          },
        };
        open(current, onAutoStop);
      });
    },
    async stop() {
      const current = take;
      if (!current) return "";
      current.finishing = true;
      clearTimeout(current.autoStop);
      // 받아쓰기가 이미 끝났으면(상한, 오류) 끝 신호가 다시 오지 않으므로 기다리지 않습니다.
      if (adapter.finish && !current.closed) {
        // 브라우저에 들은 데까지 확정해 달라고 하고, 끝 신호를 잠깐 기다립니다.
        await new Promise<void>((resolve) => {
          const timer = setTimeout(resolve, BROWSER_TALK_FINISH_MS);
          current.done = () => {
            clearTimeout(timer);
            resolve();
          };
          adapter.finish?.();
        });
      }
      if (take !== current) throw new TranscriptionCancelled();
      release(current);
      const text = join(current.base, current.finalText, current.interimText);
      if (!text && current.error) throw new TranscriptionError(current.error);
      return text;
    },
    cancel() {
      const current = take;
      if (!current) return;
      current.opened?.reject(new TranscriptionCancelled());
      current.opened = null;
      current.done?.();
      release(current);
    },
  };
}
