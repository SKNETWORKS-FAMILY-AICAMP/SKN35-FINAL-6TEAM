/**
 * 주소로 켜는 음성 실험 기능. 제품 기본값은 모두 꺼져 있습니다.
 * ?barge-in   끼어들기 스위치를 켠 채로 시작(읽는 중에 말하면 멈추기. 자기 목소리 오인 비율을 재기 전까지 기본 끔)
 * ?voice-debug 턴 시간 기록 표와 실제 말 끝 측정(끼어들기를 꺼 두어도 마이크 소리 크기로 목소리 끝 시각만 남김)
 * ?eot=b      말 끝 판정 B4. 마이크 소리 크기로 목소리 끝을 잡고 어미 규칙이 허락하면 받아쓰기를 일찍 확정합니다.
 *              상담원이 물은 뒤의 짧은 답(네, 두 번째요)도 바로 받습니다. 없으면 기본 판정(A)입니다.
 * ?barge=b    끼어들기 B. 읽는 동안에도 받아쓰기를 켜 두고, 사람 소리가 150ms 이어지면 읽는 소리를 줄이고
 *              400ms 이어지거나 읽는 글과 다른 말이 들리면 멈춥니다. 끼어든 말의 첫머리를 살립니다.
 *              끼어들기 스위치가 켜져 있을 때만 돕니다(?barge-in 과 함께). 없으면 지금 방식(A)입니다.
 * ?tts=browser 서버 음성이 켜져 있어도 브라우저 음성으로 읽기(비교용)
 * ?tts=server  실험 화면에서 서버 음성 경로를 쓰기
 * ?voice-inject 개발 서버 전용. 받아쓰기 대신 window.__voiceInject.say(글)로 넣은 글을 씁니다(끝단 시험).
 *               읽기는 실제 경로(서버 음성 또는 브라우저)를 그대로 씁니다. 배포 빌드에서는 꺼집니다.
 * ?speech-shape=off 개발 서버 전용. 말하기용 다듬기를 끄고 답 전체를 읽습니다(전후 비교용).
 */
export interface VoiceFlags {
  bargeIn: boolean;
  debug: boolean;
  tts: "auto" | "browser" | "server";
  inject: boolean;
  /** 말하기용 다듬기. 기본 켬이고 개발 서버에서만 끌 수 있습니다. */
  shape: boolean;
  /** 말 끝 판정 방식. a 는 기본, b 는 B4(실측으로 고르기 전까지 주소로만 켭니다). */
  eot: "a" | "b";
  /** 끼어들기 방식. a 는 지금 방식, b 는 끼어들기 B(실측으로 고르기 전까지 주소로만 켭니다). */
  barge: "a" | "b";
}

export function voiceFlags(search: string, dev = import.meta.env.DEV): VoiceFlags {
  const params = new URLSearchParams(search);
  const tts = params.get("tts");
  return {
    bargeIn: params.has("barge-in"),
    debug: params.has("voice-debug"),
    tts: tts === "browser" || tts === "server" ? tts : "auto",
    inject: dev && params.has("voice-inject"),
    shape: !(dev && params.get("speech-shape") === "off"),
    eot: params.get("eot") === "b" ? "b" : "a",
    barge: params.get("barge") === "b" ? "b" : "a",
  };
}

export const PAGE_VOICE_FLAGS: VoiceFlags =
  typeof window === "undefined"
    ? {
        bargeIn: false,
        debug: false,
        tts: "auto",
        inject: false,
        shape: true,
        eot: "a",
        barge: "a",
      }
    : voiceFlags(window.location.search);
