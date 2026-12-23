/**
 * 얇은 음성 줄. 음성 칸이 가려지는 곳(조건 입력 창 안, 휴대폰에서 아래로 내려 본 화면)에
 * 같은 상태와 들은 말, 마이크 단추를 한 줄로 보입니다. 상태는 음성 칸과 같은 계산(voiceStatus)을 씁니다.
 */
import { useContext } from "react";
import { useMicLevel } from "./micLevel";
import { VoiceBarContext, type VoiceBarModel } from "./voiceBarContext";

export function MicrophoneIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <rect x="8.5" y="2.5" width="7" height="12" rx="3.5" />
      <path d="M5 10.5v1a7 7 0 0 0 14 0v-1M12 18.5v3M8.5 21.5h7" />
    </svg>
  );
}

/**
 * 창이 열려 있으면 대화 칸의 입력칸은 창 뒤에 가려집니다. 대기와 추가 질문 대기의 안내("아래 칸에 적어 주세요")
 * 대신 창을 띄운 채로 할 수 있는 일을 적습니다.
 */
function detailFor(bar: VoiceBarModel, placement: "window" | "dock"): string {
  if (bar.heard) return `"${bar.heard}"`;
  if (placement === "window" && (bar.status.kind === "idle" || bar.status.kind === "awaiting"))
    return bar.talk && bar.micDisabled
      ? "누르고 말하기를 누르고 말씀하세요"
      : "마이크를 켜면 창을 띄운 채로 말할 수 있어요";
  return bar.status.detail;
}

export function VoiceBar({ placement }: { placement: "window" | "dock" }) {
  const bar = useContext(VoiceBarContext);
  const level = useMicLevel(bar?.level);
  if (!bar) return null;
  return (
    <div
      className="voice-bar"
      data-placement={placement}
      data-status={bar.status.kind}
      data-testid={`voice-bar-${placement}`}
    >
      {/* 듣는 중에 마이크 소리 크기를 받으면 점이 그 크기만큼 커집니다. */}
      <span
        className="voice-bar-dot"
        aria-hidden="true"
        data-level={bar.level ? level : undefined}
      />
      {/* 창 안에서는 뒤쪽 음성 칸을 읽을 수 없어 여기서 상태를 알립니다. 아래쪽 줄은 음성 칸과 겹치지 않게 조용히 둡니다. */}
      <p className="voice-bar-text" role={placement === "window" ? "status" : undefined}>
        <strong>{bar.status.label}</strong>
        <span>{detailFor(bar, placement)}</span>
      </p>
      {bar.reading ? (
        <button type="button" className="voice-bar-button voice-bar-stop" onClick={bar.stopReading}>
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" />
          </svg>
          그만 읽기
        </button>
      ) : (
        <>
          {/* 브라우저 인식이 없어 마이크를 켤 수 없으면 누르고 말하기만 둡니다. */}
          {!(bar.talk && !bar.micEnabled && bar.micDisabled) && (
            <button
              type="button"
              className="voice-bar-button"
              aria-pressed={bar.micEnabled}
              onClick={bar.toggleMic}
              disabled={!bar.micEnabled && bar.micDisabled}
            >
              <MicrophoneIcon />
              {bar.micEnabled ? "마이크 끄기" : "마이크 켜기"}
            </button>
          )}
          {bar.talk && (
            <button
              type="button"
              className="voice-bar-button"
              aria-pressed={bar.talk.pressed}
              onClick={bar.talk.run}
              disabled={bar.talk.disabled}
            >
              <MicrophoneIcon />
              {bar.talk.label}
            </button>
          )}
        </>
      )}
    </div>
  );
}
