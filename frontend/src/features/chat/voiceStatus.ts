/**
 * 음성 상담의 지금 상태를 한 가지로 정합니다.
 *
 * 실제로 받은 신호만 봅니다: 마이크와 받아쓰기, 보내기 전 확인, 상담 서버 응답, 업무팀 이벤트,
 * 읽기 소리가 실제로 나기 시작한 때, 고객이 끊은 방법, 오류와 한도. 진행률이나 남은 시간은 만들지 않습니다.
 * 같은 결과를 음성 칸과 얇은 음성 줄이 함께 씁니다.
 */
import type { Team } from "../../api/client";
import { TEAM_LABELS, type DisplayStatus } from "../office/officeState";
import type { SpeakingKind, VoicePhase } from "./voiceState";

export type VoiceStatusKind =
  /** 아직 아무것도 하지 않음 */
  | "idle"
  /** 음성 연결 준비 */
  | "preparing"
  /** 듣는 중 */
  | "listening"
  /** 발화 인식 중 */
  | "recognizing"
  /** 고객 질문 이해 중 */
  | "understanding"
  /** 에이전트 업무 처리 중 */
  | "working"
  /** 답변 준비 중 */
  | "answering"
  /** 말하는 중 */
  | "speaking"
  /** 고객의 추가 질문 대기 */
  | "awaiting"
  /** 고객 끼어들기 */
  | "barge_in"
  /** 음성 중단 */
  | "stopped"
  /** 재시도 */
  | "retrying"
  /** 이용 제한 */
  | "limited"
  /** 연결 오류 */
  | "error";

export const VOICE_STATUS_LABEL: Record<VoiceStatusKind, string> = {
  idle: "음성 상담 대기",
  preparing: "음성 연결 준비 중",
  listening: "듣는 중",
  recognizing: "말씀 인식 중",
  understanding: "질문 이해 중",
  working: "에이전트 작업 중",
  answering: "답변 준비 중",
  speaking: "말하는 중",
  awaiting: "추가 질문 대기",
  barge_in: "끼어들기 감지",
  stopped: "음성 중단",
  retrying: "다시 연결 중",
  limited: "이용 제한",
  error: "연결 오류",
};

export interface VoiceStatusInput {
  phase: VoicePhase;
  speakingKind: SpeakingKind | null;
  /** 지금 읽는 답의 소리가 실제로 나기 시작했는지. */
  audible: boolean;
  micEnabled: boolean;
  /** 마이크를 여는 중(아직 소리를 받기 전). */
  preparing: boolean;
  /** 누르고 말하기로 녹음하는 중. */
  recording: boolean;
  /** 녹음한 말을 글로 바꾸는 중. */
  converting: boolean;
  /** 받아쓴 말이 있거나 말소리가 들리는 중. */
  heard: boolean;
  /** 받아쓴 말을 상담 서버로 보내기 전에 확인하는 중. */
  understanding: boolean;
  /** 어느 상품인지 고객에게 되물은 상태. */
  confirming: boolean;
  /** 받은 업무팀 이벤트로 본 지금 일하는 팀. 없으면 null 이고 팀 이름을 지어내지 않습니다. */
  team: { team: Team; message: string } | null;
  runStatus: DisplayStatus | undefined;
  /** 마지막 고객 말 뒤에 답이 와 있는지. */
  answered: boolean;
  interruption: "barge_in" | "stopped" | null;
  retry: { attempt: number; max: number } | null;
  error: string | null;
  errorKind: "connection" | "limit" | null;
  notice: string | null;
  /** 대화 서버 오류(음성 턴이 아닌 경우). */
  chatError: string | null;
  chatLimited: boolean;
  /** 읽는 동안 말소리로 끊을 수 있는지. 안내 문구에만 씁니다. */
  bargeIn: boolean;
  /** 보낸 말의 답을 기다리는 동안에도 듣고 있는지. */
  waitHearing?: boolean;
  /** 기다리는 답을 소리 없이 화면에만 둘지(취소, 줄 세움, 너무 늦음, 그만 읽기). */
  quietReply?: boolean;
  /** 기다리는 동안 들은 새 질문을 앞 답 다음에 보내려고 줄 세웠는지. */
  queued?: boolean;
}

export interface VoiceStatus {
  kind: VoiceStatusKind;
  label: string;
  detail: string;
}

function status(kind: VoiceStatusKind, detail: string, label = VOICE_STATUS_LABEL[kind]) {
  return { kind, label, detail };
}

function waiting(input: VoiceStatusInput): VoiceStatus {
  if (input.waitHearing && input.heard)
    return status("recognizing", "답을 기다리는 동안에도 말씀을 들어요");
  if (input.queued) return status("answering", "앞 답이 오면 방금 말씀을 이어서 보내요");
  if (input.quietReply && input.waitHearing)
    return status("listening", "앞 답은 오면 화면에만 둬요. 다음 질문을 말씀하셔도 돼요");
  if (input.understanding)
    return status("understanding", "받아쓴 말에서 상품 이름과 숫자를 확인하고 있어요");
  if (input.team)
    return status(
      "working",
      input.team.message || "받은 작업을 처리하고 있어요",
      `${TEAM_LABELS[input.team.team]} 작업 중`,
    );
  if (input.runStatus === "pending" || input.runStatus === "running")
    return status("working", "업무팀이 받은 작업을 처리하고 있어요");
  return status(
    "answering",
    input.waitHearing
      ? "마이크 켜짐 · 기다리는 동안 취소나 다음 질문을 말씀하셔도 돼요"
      : input.micEnabled
        ? "마이크 켜짐 · 답이 나오면 다시 들어요"
        : "상담 답을 만들고 있어요",
  );
}

// 상담 서버 요청이 실패한 것은 마이크나 받아쓰기 연결 오류와 다른 이름으로 알립니다.
const REQUEST_FAILED = "상담 요청 실패";

export function voiceStatus(input: VoiceStatusInput): VoiceStatus {
  if (input.error) {
    if (input.errorKind === "limit") return status("limited", input.error);
    return status(
      "error",
      input.error,
      input.error === input.chatError ? REQUEST_FAILED : undefined,
    );
  }
  if (input.retry)
    return status(
      "retrying",
      `음성 인식 연결이 끊겨 다시 듣는 중이에요 (${input.retry.attempt}/${input.retry.max})`,
    );
  if (input.preparing) return status("preparing", "브라우저가 마이크를 여는 중이에요");
  if (input.recording) return status("listening", "말씀을 마치면 보내기를 누르세요");
  if (input.converting) return status("recognizing", "말씀을 글로 바꾸는 중이에요");

  if (input.phase === "speaking" && input.speakingKind === "content") {
    if (!input.audible) return status("answering", "답을 읽을 목소리를 준비하고 있어요");
    if (!input.micEnabled) return status("speaking", "그만 읽기를 누르면 멈춰요");
    return status(
      "speaking",
      input.bargeIn
        ? "마이크 켜짐 · 말씀하시면 읽기를 멈춰요"
        : "마이크 켜짐 · 답 읽기가 끝나면 다시 들어요",
    );
  }
  // 즉시 반응("네, 잠시만요")을 읽는 동안에도 답은 아직 오지 않았습니다.
  if (input.phase === "sending" || input.phase === "speaking") return waiting(input);

  if (input.phase === "listening" || input.phase === "transcribing") {
    if (input.interruption === "barge_in")
      return status(
        "barge_in",
        input.heard ? "말씀을 듣고 있어요. 끝나면 바로 보내요" : "말씀하셔서 읽기를 멈췄어요",
      );
    if (input.heard) return status("recognizing", "말씀을 마치면 바로 보내요");
    // 되물은 뒤에는 고객 답을 듣는 중이라는 것을 먼저 알립니다(바쁜 것처럼 보이면 고객이 기다립니다).
    if (input.confirming)
      return status("listening", "어느 상품인지 말씀하시거나 아래에서 골라 주세요");
    if (input.interruption === "stopped")
      return status("stopped", "읽기를 멈췄어요. 마이크는 켜져 있어요");
    return status("listening", "말씀을 마치면 바로 보내요");
  }

  if (input.chatError)
    return input.chatLimited
      ? status("limited", input.chatError)
      : status("error", input.chatError, REQUEST_FAILED);
  if (input.interruption === "stopped")
    return status("stopped", input.notice ?? "읽기를 멈췄어요. 마이크를 누르거나 글로 이어 가세요");
  if (input.confirming)
    return status("awaiting", "어느 상품인지 아래에서 고르거나 글로 적어 주세요");
  if (input.team || input.runStatus === "pending" || input.runStatus === "running")
    return waiting({ ...input, understanding: false });
  if (input.runStatus === "needs_input")
    return status("awaiting", "대화 기록의 질문에 답하거나 화면에서 골라 주세요");
  if (input.answered || input.runStatus === "completed")
    return status("awaiting", "마이크를 누르거나 아래 칸에 이어서 적어 주세요");
  return status("idle", "마이크로 말하거나 아래 칸에 적어 주세요");
}
