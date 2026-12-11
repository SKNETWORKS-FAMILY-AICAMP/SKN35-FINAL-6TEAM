/**
 * 끝단 시험용 받아쓰기 바꿔 끼우기(개발 서버 전용, ?voice-inject).
 * 마이크와 Web Speech 대신 시험이 넣은 글을 확정된 말로 넘깁니다. 읽기는 원래 어댑터를 그대로 씁니다.
 * 그래서 이 경로로 잰 시간에는 받아쓰기 확정까지의 시간과 스피커 출력 지연이 빠져 있습니다.
 */
import type { RecognitionCallbacks, SpeechAdapter } from "./browserSpeech";

declare global {
  interface Window {
    __voiceInject?: {
      /** 듣는 중이면 글을 말한 것처럼 넣고 true. 듣는 중이 아니면 false. */
      say: (text: string) => boolean;
      listening: () => boolean;
    };
  }
}

// 개발 모드(StrictMode)는 상태 초기화를 두 번 해서 어댑터가 둘 생길 수 있습니다.
// 어느 쪽이 쓰이든 시험 손잡이가 닿도록 듣는 대상은 모듈 하나에 둡니다.
let listener: RecognitionCallbacks | null = null;

function install() {
  if (typeof window === "undefined" || window.__voiceInject) return;
  window.__voiceInject = {
    say(text) {
      const current = listener;
      if (!current) return false;
      current.activity(true);
      current.result(text, "");
      current.activity(false);
      return true;
    },
    listening: () => listener !== null,
  };
}

export function withInjectedRecognition(base: SpeechAdapter): SpeechAdapter {
  install();
  return {
    ...base,
    recognitionSupported: true,
    // 넣은 글은 이미 확정된 말이라 일찍 확정(B4)할 것이 없습니다.
    finish: undefined,
    listen(callbacks) {
      listener = callbacks;
      callbacks.ready?.();
      return () => {
        if (listener === callbacks) listener = null;
      };
    },
  };
}
