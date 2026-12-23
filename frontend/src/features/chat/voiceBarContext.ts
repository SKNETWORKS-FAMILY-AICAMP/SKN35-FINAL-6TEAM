/** 얇은 음성 줄이 읽는 값. ChatPanel 이 채우고, 바깥에서는 null 이라 줄을 그리지 않습니다. */
import { createContext } from "react";
import type { MicLevelStore } from "./micLevel";
import type { VoiceStatus } from "./voiceStatus";

export interface VoiceBarModel {
  status: VoiceStatus;
  /** 지금 받아쓰는 고객 말. 없으면 빈 글. */
  heard: string;
  micEnabled: boolean;
  /** 마이크를 켤 수 없음(브라우저 미지원, 대화 잠김). */
  micDisabled: boolean;
  /** 답을 읽는 중이면 마이크 대신 그만 읽기를 보입니다. */
  reading: boolean;
  toggleMic: () => void;
  stopReading: () => void;
  /** 서버 받아쓰기를 쓸 때의 누르고 말하기 단추. 브라우저 인식이 없으면 이것이 유일한 말하기 길입니다. */
  talk: { label: string; pressed: boolean; disabled: boolean; run: () => void } | null;
  /** 듣는 중이고 마이크 소리 크기를 받을 때만 있습니다. 점이 소리 크기만큼 커집니다. */
  level: MicLevelStore | null;
}

export const VoiceBarContext = createContext<VoiceBarModel | null>(null);
