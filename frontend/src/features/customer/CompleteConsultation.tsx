import { useState } from "react";
import { Modal } from "../pc-consult/components/ui";
import "./myPage.css";

/** 상담을 끝내기 전에 한 번 더 묻고, 끝나면 새 상담으로 넘긴다. */
export function CompleteConsultation({
  complete,
  onRestart,
}: {
  complete: () => Promise<void>;
  onRestart: () => void;
}) {
  const [step, setStep] = useState<"closed" | "ask" | "busy" | "done">("closed");
  const [error, setError] = useState("");

  async function finish() {
    setStep("busy");
    setError("");
    try {
      await complete();
      setStep("done");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "상담을 끝내지 못했습니다.");
      setStep("ask");
    }
  }

  return (
    <>
      <button
        type="button"
        className="pc-button pc-secondary consult-complete"
        onClick={() => setStep("ask")}
      >
        상담 완료
      </button>
      {step === "done" ? (
        <Modal key="done" title="상담을 끝냈습니다" className="consult-dialog is-done">
          <p>새 상담은 처음 화면부터 다시 시작합니다.</p>
          <div className="pc-actions pc-app pc-embedded">
            <button
              type="button"
              className="pc-button pc-primary"
              onClick={() => {
                setStep("closed");
                onRestart();
              }}
            >
              새 상담 시작
            </button>
          </div>
        </Modal>
      ) : (
        step !== "closed" && (
          <Modal
            key="ask"
            title="상담을 끝낼까요?"
            className="consult-dialog is-ask"
            onClose={step === "busy" ? undefined : () => setStep("closed")}
          >
            <p>끝낸 상담에는 말을 더 보낼 수 없습니다.</p>
            {error && <p role="alert">{error}</p>}
            <div className="pc-actions pc-app pc-embedded">
              <button
                type="button"
                className="pc-button pc-secondary"
                disabled={step === "busy"}
                onClick={() => setStep("closed")}
              >
                계속 상담
              </button>
              <button
                type="button"
                className="pc-button pc-primary"
                disabled={step === "busy"}
                onClick={() => void finish()}
              >
                {step === "busy" ? "끝내는 중" : "상담 끝내기"}
              </button>
            </div>
          </Modal>
        )
      )}
    </>
  );
}
