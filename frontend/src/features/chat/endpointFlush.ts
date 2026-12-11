/**
 * 말 끝 판정 B4(?eot=b): 마이크 소리 크기로 잡은 목소리 끝에서, 어미 규칙이 허락하면 받아쓰기를 일찍 확정합니다.
 * 브라우저(Chrome)는 확정 결과를 목소리가 끝나고 한참 뒤에 주기도 합니다. 그 기다림을 recognition.stop() 으로 줄입니다.
 * 이어질 조짐(조사, 연결어미, 채움말)이면 일찍 확정하지 않고 기본 경로(확정 결과 뒤 규칙 대기)에 맡깁니다.
 * 소리는 남기지 않습니다. 시각과 받아쓴 글만 봅니다.
 */
import type {
  EndpointContext,
  EndpointDecision,
  EndpointPolicy,
  EndpointRule,
} from "./endpointPolicy";

/**
 * 목소리 끝에서 받아쓰기를 멈추기까지 기다리는 시간(ms). 여기 없는 규칙(이어질 조짐)은 일찍 멈추지 않습니다.
 * 감지기는 목소리 끝을 약 0.4초 뒤에 알리므로, 그보다 짧은 값은 알리자마자 멈춥니다.
 * 처음 값이고 실측(A4)으로 고칩니다.
 */
export const FLUSH_DELAY_MS: Readonly<Partial<Record<EndpointRule, number>>> = {
  answer: 400,
  final: 600,
  short: 900,
  default: 1200,
};
/** 소리는 이어지는데 받아쓴 글이 이만큼 그대로면 주변 소리로 보고 판정합니다. 목소리 끝 뒤 큰 소리로 미룰 때의 상한이기도 합니다. */
export const STALL_MS = 1500;
/**
 * 지금 글이 처음 생기기 이보다 전에 끝난 목소리는 이 말의 끝으로 보지 않습니다.
 * "네"처럼 짧은 말은 목소리가 끝난 뒤에 글이 생기므로 0 으로 두지 않습니다.
 */
export const STALE_VOICE_MS = 1000;

export interface FlushInput {
  /** 받아쓴 글(확정과 잠정을 이은 것). */
  text: string;
  /** 지금 글이 처음 생긴 시각과 마지막으로 바뀐 시각(ms). */
  textSince: number;
  textAt: number;
  /** 감지기가 목소리로 보는 중인지. */
  speaking: boolean;
  /** 지금 이어지는 소리가 시작된 시각. 목소리로 보는 중이 아니면 null. */
  speakingSince: number | null;
  /** 감지기가 알린 마지막 목소리 끝(실제 목소리 시각). */
  voiceEnd: number | null;
  /** 마지막으로 큰 소리가 난 시각. 감지기가 알려 주지 않으면 null. */
  lastLoud: number | null;
  context: EndpointContext;
}

export interface FlushPlan {
  /** 받아쓰기를 멈출 시각(ms). */
  at: number;
  trigger: "voice" | "stall";
  /** 시간 기록에 남길 판정. delayMs 는 기준 시각(목소리 끝 또는 글이 멈춘 때)부터 잰 값입니다. */
  decision: EndpointDecision;
}

export function planFlush(input: FlushInput, policy: EndpointPolicy): FlushPlan | null {
  if (!input.text.trim()) return null;
  const { rule } = policy(input.text, input.context);
  const delay = FLUSH_DELAY_MS[rule];
  if (delay === undefined) return null;
  const cap = Math.max(delay, STALL_MS);
  if (input.speaking) {
    // 감지기는 아직 목소리라고 보지만 받아쓴 글이 멈췄습니다. 주변 말소리나 소음이 이어지는 경우라 상한을 둡니다.
    // 글이 생긴 뒤에 다시 말하기 시작했으면 그때부터 잽니다. 이어 말한 첫머리가 받아쓰기에 늦게 나타나도 자르지 않습니다.
    const from = Math.max(input.textAt, input.speakingSince ?? input.textAt);
    return { at: from + cap, trigger: "stall", decision: { rule, delayMs: cap } };
  }
  const end = input.voiceEnd;
  if (end === null || end < input.textSince - STALE_VOICE_MS) return null;
  // 목소리 끝 뒤에 큰 소리가 났으면 말이 이어지는지 아직 모릅니다. 그 소리 뒤로 다시 재되 상한을 넘기지 않습니다.
  const loud = input.lastLoud !== null && input.lastLoud > end ? input.lastLoud : end;
  return {
    at: Math.min(loud + delay, end + cap),
    trigger: "voice",
    decision: { rule, delayMs: delay },
  };
}
