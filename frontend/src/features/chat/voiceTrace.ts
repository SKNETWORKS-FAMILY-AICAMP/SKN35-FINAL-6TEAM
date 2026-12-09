/**
 * 측정 화면(?voice-debug)에서 실제 말 끝을 잽니다. 마이크 소리 크기 감지기가 알려 준 목소리 구간을
 * 말 끝 판정 시각과 맞춰, 턴마다 실제 목소리가 끝난 시각(voiceEnd)과 판정 뒤에 목소리가 다시 난 시각
 * (voiceAfterEndpoint)을 남깁니다. 소리는 남기지 않고 시각만 다룹니다.
 */

/** 판정 뒤 이 시간 안에 목소리가 다시 나면 말을 끊었을 수 있다고 봅니다. */
export const RESUME_WINDOW_MS = 2000;
/** 판정 때 이어지던 목소리가 판정 뒤로 이만큼 넘게 계속되면 말을 끊은 것으로 봅니다. */
export const CONTINUE_MS = 300;
/** 판정보다 이만큼 넘게 먼저 끝난 목소리는 이 말이 아닌 앞 소리로 보고 쓰지 않습니다. */
export const STALE_MS = 6000;

export type TraceMark = "voiceEnd" | "voiceAfterEndpoint";

interface Segment {
  start: number;
  /** 상담원이 말하는 중에 시작한 목소리. 스피커 소리일 수 있어 말 끝으로 쓰지 않습니다. */
  overSpeech: boolean;
}

export interface VoiceTrace {
  /** 감지기 신호. at 은 실제 목소리가 시작되거나 끝난 시각, agentSpeaking 은 그때 상담원이 말하는 중이었는지. */
  activity(speaking: boolean, at: number, agentSpeaking: boolean): void;
  /**
   * 음성 턴의 말 끝을 판정했습니다. 턴 기록을 시작할 때 넣을 시각을 돌려줍니다.
   * 판정 때 목소리가 아직 이어지면 빈 값을 돌려주고, 그 목소리가 끝날 때 mark 로 남깁니다.
   */
  decided(turnId: number, at: number): Partial<Record<TraceMark, number>>;
  /** 지금 이어지는 목소리로 끼어들기를 받아들였습니다. 상담원이 말하는 중에 시작했어도 사람 말로 봅니다. */
  heard(): void;
  /** 재지 않는 턴(누르고 말하기, 줄 세운 턴). 그 앞의 목소리를 다음 턴에 쓰지 않게 비웁니다. */
  forget(): void;
  reset(): void;
}

export function createVoiceTrace(
  mark: (turnId: number, mark: TraceMark, at: number) => void,
): VoiceTrace {
  let active: Segment | null = null;
  let last: (Segment & { end: number }) | null = null;
  /** 판정 때 목소리가 이어지던 턴. */
  let pending: { turnId: number; at: number } | null = null;
  /** 마지막으로 판정한 턴. */
  let decision: { turnId: number; at: number } | null = null;

  return {
    activity(speaking, at, agentSpeaking) {
      if (speaking) {
        if (active) return;
        active = { start: at, overSpeech: agentSpeaking };
        if (decision && at >= decision.at && at - decision.at <= RESUME_WINDOW_MS)
          mark(decision.turnId, "voiceAfterEndpoint", at);
        return;
      }
      if (!active) return;
      const ended = { ...active, end: at };
      active = null;
      last = ended;
      if (pending && ended.start <= pending.at) {
        mark(pending.turnId, "voiceEnd", at);
        if (at - pending.at >= CONTINUE_MS) mark(pending.turnId, "voiceAfterEndpoint", pending.at);
        pending = null;
      }
    },
    decided(turnId, at) {
      decision = { turnId, at };
      pending = null;
      const marks: Partial<Record<TraceMark, number>> = {};
      if (active && !active.overSpeech && active.start <= at) {
        pending = { turnId, at };
        return marks;
      }
      // 판정과 이 호출 사이에 새 목소리가 시작됐으면 판정 뒤에 다시 말한 것입니다.
      if (active && active.start > at && active.start - at <= RESUME_WINDOW_MS)
        marks.voiceAfterEndpoint = active.start;
      const ended = last;
      last = null;
      if (!ended || ended.overSpeech || ended.start > at || at - ended.end > STALE_MS) return marks;
      marks.voiceEnd = ended.end;
      // 판정과 이 호출 사이에 끝난 목소리는 판정 뒤까지 이어진 것입니다.
      if (ended.end - at >= CONTINUE_MS) marks.voiceAfterEndpoint = at;
      return marks;
    },
    heard() {
      if (active) active.overSpeech = false;
    },
    forget() {
      last = null;
      pending = null;
      decision = null;
    },
    reset() {
      active = null;
      last = null;
      pending = null;
      decision = null;
    },
  };
}
