import { recommended } from "../recommendation";
import { useState } from "react";
import {
  acceptRecommendation,
  delegatesBuild,
  chooseShown,
  consent,
  useScreenCommand,
} from "../../chat/screenCommands";
import { CoolingPicker } from "./CoolingPicker";
import type { FanSelection, Part } from "../types";
import {
  CATEGORY_LABELS,
  won,
  type Candidate,
  type CandidateResult,
  type Category,
  type Progress,
} from "../types";
import { Modal, PartGlyph, ValidationDetails } from "./ui";
import { CandidateCard } from "./CandidateCard";

interface Props {
  category: Category;
  result: CandidateResult | null;
  progress: Progress | null;
  pending: boolean;
  error: string | null;
  budget: number;
  onRecommend: () => string;
  onChoose: (candidate: Candidate, allowUnknown?: boolean, fans?: FanSelection[]) => void | boolean;
  selectedCooler?: Part;
  onRetry: () => void;
  onMoreGpu?: (previous: CandidateResult) => Promise<CandidateResult>;
  onBudget: () => void;
  onBack: () => void;
  onEditSurvey: () => void;
  canBudget: boolean;
  editing: boolean;
}

export function CandidateScreen({
  category,
  result,
  progress,
  pending,
  error,
  budget,
  onRecommend,
  onChoose,
  selectedCooler,
  onRetry,
  onMoreGpu,
  onBudget,
  onBack,
  onEditSurvey,
  canBudget,
  editing,
}: Props) {
  const [visible, setVisible] = useState(10);
  const [unknownVisible, setUnknownVisible] = useState(10);
  const [loadingMore, setLoadingMore] = useState<CandidateResult | null>(null);
  const [exhausted, setExhausted] = useState<CandidateResult | null>(null);
  const [loadError, setLoadError] = useState<{ result: CandidateResult; message: string } | null>(
    null,
  );
  async function moreGpu(previous: CandidateResult) {
    if (!onMoreGpu || loadingMore === previous) return;
    setLoadingMore(previous);
    setLoadError(null);
    try {
      const next = await onMoreGpu(previous);
      if (next.passed.length <= previous.passed.length) setExhausted(next);
      setVisible((count) => count + 10);
    } catch (error) {
      setLoadError({
        result: previous,
        message: error instanceof Error ? error.message : "추가 GPU 후보를 불러오지 못했습니다.",
      });
    } finally {
      setLoadingMore((current) => (current === previous ? null : current));
    }
  }
  const [warning, setWarning] = useState<Candidate | null>(null);
  const label = CATEGORY_LABELS[category];
  const onlyReview = Boolean(result && !result.passed.length && result.needsReview.length);
  const cooling = category === "cooler" && result?.basis === "api" && result.passed.length > 0;
  const [reviewOpen, setReviewOpen] = useState(false);
  useScreenCommand(
    (text) => {
      if (!warning && (acceptRecommendation.test(text) || delegatesBuild(text)))
        return onRecommend();
      if (text === "다시 시도" && error) {
        onRetry();
        return "후보를 다시 요청했습니다.";
      }
      if (pending || error || !result) return;
      if (!warning && /^(?:이전(?: 단계)?|견적으로 돌아가기)$/.test(text)) {
        onBack();
        return "이전 단계로 이동합니다.";
      }
      if (
        !warning &&
        canBudget &&
        /^(?:이 부품에 예산 더 쓰기|예산 다시 나누기|부품 예산 조정)$/.test(text)
      ) {
        onBudget();
        return "이 부품에 쓸 금액을 말씀해 주세요.";
      }
      if (warning) {
        if (text === "취소" || text === "다른 후보 보기") {
          setWarning(null);
          return "후보 목록으로 돌아갑니다.";
        }
        if (consent.test(text) || text === "주의사항을 확인하고 선택") {
          if (onChoose(warning, true) === false) return "현재 선택할 수 없는 후보입니다.";
          setWarning(null);
          return warning.part.name + " 선택";
        }
        return;
      }
      if (/^(?:후보\s*)?더\s*(?:보기|보여\s*줘)$/.test(text)) {
        if (visible < result.passed.length) setVisible((n) => n + 10);
        else if (category === "gpu" && onMoreGpu && exhausted !== result) void moreGpu(result);
        return "후보 목록을 확인해 주세요.";
      }
      const shown = [
        ...result.passed.slice(0, visible),
        ...(onlyReview || reviewOpen ? result.needsReview.slice(0, unknownVisible) : []),
      ];
      return chooseShown(
        text,
        shown,
        (c) => c.part.name,
        (c) => {
          if (result.needsReview.includes(c)) {
            setWarning(c);
            return "확인이 필요한 항목이 있습니다. 주의사항을 확인해 주세요.";
          }
          if (onChoose(c) === false) return "현재 선택할 수 없는 후보입니다.";
          return c.part.name + " 선택";
        },
        label,
        recommended,
        true,
      );
    },
    !cooling || !!warning,
    [
      category,
      warning?.part.source_key,
      ...(result?.passed.slice(0, visible) ?? []).map((c) => c.part.source_key),
      ...(onlyReview || reviewOpen
        ? (result?.needsReview.slice(0, unknownVisible) ?? []).map((c) => c.part.source_key)
        : []),
    ].join("|"),
    !warning && !pending && !error && result?.basis === "api" && !result.handoff?.required
      ? onRecommend
      : undefined,
  );
  const phase = progress?.phase;
  const message =
    phase === "loading"
      ? "부품 카탈로그를 불러오고 있습니다."
      : phase === "validation"
        ? `검증팀이 호환성을 확인하고 있습니다 (${progress?.completed ?? 0}/${progress?.total ?? 0})`
        : phase === "ready"
          ? "팀이 검증 결과를 정리하고 있습니다."
          : `설계팀이 ${label} 후보를 찾고 있습니다.`;
  const reviewList = result && (
    <details
      className={`pc-unknown${onlyReview ? " pc-unknown-primary" : ""}`}
      data-testid="pc-unknown"
      open={onlyReview || reviewOpen}
      onToggle={(event) => setReviewOpen(event.currentTarget.open)}
    >
      <summary>
        <span>
          확인이 필요한 후보
          <strong>{result.needsReview.length}</strong>
        </span>
      </summary>
      <div className="pc-unknown-body">
        {result.needsReview.slice(0, unknownVisible).map((candidate) => (
          <CandidateCard
            key={candidate.part.source_key}
            candidate={candidate}
            reviewOnly
            onChoose={() => setWarning(candidate)}
          />
        ))}
        {unknownVisible < result.needsReview.length && (
          <button
            className="pc-button pc-more"
            onClick={() => setUnknownVisible((count) => count + 10)}
          >
            확인 필요 후보 더 보기
          </button>
        )}
      </div>
    </details>
  );
  const toolbar = result && (
    <div className="pc-list-toolbar">
      {canBudget && (
        <button className="pc-button pc-secondary" onClick={onBudget}>
          이 부품에 예산 더 쓰기 <span aria-hidden="true">↗</span>
        </button>
      )}
    </div>
  );
  return (
    <section className="pc-selection" aria-busy={pending}>
      <div className="pc-section-heading">
        <div>
          <h1>{editing ? `${label}, 다시 골라 주세요.` : `${label} 후보를 골라 주세요.`}</h1>
        </div>
        <span className="pc-budget-chip">
          이 부품 한도 <strong>{won(budget)}</strong>
        </span>
      </div>
      {pending ? (
        <div className="pc-loading" role="status">
          <div className="pc-spinner" />
          <h2>{message}</h2>
        </div>
      ) : error ? (
        <div className="pc-empty" role="alert">
          <h2>후보를 불러오지 못했습니다.</h2>
          <p>{error}</p>
          <button className="pc-button pc-primary" onClick={onRetry}>
            다시 시도
          </button>
        </div>
      ) : (
        result && (
          <>
            {onlyReview && toolbar}
            {onlyReview && reviewList}
            {result.policyLabel && <p className="pc-notice">{result.policyLabel}</p>}
            {result.handoff?.required && (
              <div className="pc-warning" role="status">
                <strong>담당자가 확인해야 합니다.</strong>
                <ul>
                  {result.handoff.reasons.map((reason) => (
                    <li key={reason}>{reason}</li>
                  ))}
                </ul>
                <p>
                  후보를 살펴보실 수 있지만, 담당자 확인이 필요한 견적은 자동 확정하지 않습니다.
                </p>
              </div>
            )}
            {result.passed.length > 0 ? (
              <div className="pc-list-head">
                <div className="pc-list-title">
                  <h2>
                    후보 <span>{result.passed.length}</span>
                  </h2>
                </div>
                {!onlyReview && toolbar}
              </div>
            ) : (
              !onlyReview && toolbar
            )}
            {result.passed.length === 0 && result.needsReview.length === 0 && (
              <div className="pc-empty">
                <PartGlyph category={category} />
                <h2>지금 조건에 맞는 후보가 없습니다.</h2>
                {["case", "psu", "gpu", "cpu"].includes(category) &&
                  result.criteria.map((reason) => <p key={reason}>{reason}</p>)}
                <div className="pc-actions">
                  {canBudget && (
                    <button className="pc-button pc-primary" onClick={onBudget}>
                      예산 다시 나누기
                    </button>
                  )}
                  <button className="pc-button pc-secondary" onClick={onEditSurvey}>
                    설문 조건 바꾸기
                  </button>
                  <button className="pc-button pc-secondary" onClick={onBack}>
                    이전으로
                  </button>
                </div>
              </div>
            )}
            {cooling ? (
              <CoolingPicker
                onRecommend={onRecommend}
                result={result}
                visible={visible}
                onMore={() => setVisible((count) => count + 10)}
                selected={selectedCooler}
                budget={budget}
                onNext={(choice, fans) => onChoose(choice, false, fans)}
              />
            ) : (
              <div className="pc-candidate-list">
                {result.passed.slice(0, visible).map((candidate) => (
                  <CandidateCard
                    key={candidate.part.source_key}
                    candidate={candidate}
                    onChoose={() => onChoose(candidate)}
                  />
                ))}
              </div>
            )}
            {!(category === "cooler" && result.basis === "api") &&
              visible < result.passed.length && (
                <button
                  className="pc-button pc-more"
                  onClick={() => setVisible((count) => count + 10)}
                >
                  후보 더 보기 ({Math.min(visible, result.passed.length)}/{result.passed.length})
                </button>
              )}
            {result.passed.length > 0 && result.needsReview.length > 0 && reviewList}
            {onMoreGpu &&
              result.basis === "api" &&
              result.passed.length > 0 &&
              visible >= result.passed.length &&
              result.passed.length < 64 &&
              result.passed.length + result.rejectedCount >= 10 &&
              (exhausted === result ? (
                <p role="status">현재 조건의 GPU 후보를 모두 확인했습니다.</p>
              ) : (
                <button
                  type="button"
                  className="pc-button pc-more"
                  disabled={loadingMore === result}
                  onClick={() => void moreGpu(result)}
                >
                  {loadingMore === result ? "추가 GPU 후보 확인 중" : "GPU 후보 더 확인하기"}
                </button>
              ))}
            {loadError?.result === result && (
              <p className="pc-error" role="alert">
                {loadError.message}
              </p>
            )}
          </>
        )
      )}
      <div className="pc-actions pc-bottom-actions">
        <button className="pc-button pc-secondary" onClick={onBack}>
          ← {editing ? "견적으로 돌아가기" : "이전 단계"}
        </button>
      </div>
      {warning && (
        <Modal
          consultationInput
          title="확인하지 못한 항목이 있습니다"
          onClose={() => setWarning(null)}
        >
          <p>{warning.part.name}</p>
          <ValidationDetails
            validation={{
              ...warning.validation,
              checks: warning.validation.checks.filter((check) => check.status === "UNKNOWN"),
            }}
          />
          <p className="pc-warning">
            확인 필요 상태로 견적에 담습니다. 호환성 통과로 바뀌지 않습니다.
          </p>
          <div className="pc-actions">
            <button className="pc-button pc-secondary" onClick={() => setWarning(null)}>
              다른 후보 보기
            </button>
            <button
              className="pc-button pc-primary"
              onClick={() => {
                onChoose(warning, true);
                setWarning(null);
              }}
            >
              주의사항을 확인하고 선택
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}
