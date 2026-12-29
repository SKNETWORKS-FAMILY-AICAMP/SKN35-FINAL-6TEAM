"""상담 유형 분류의 재현 가능한 로컬 기준선. import만으로 학습하지 않는다."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from .engine import RuntimeErrorCode

LABELS = {"배송", "품질", "가격", "응대", "환불", "기타"}
ABSTAIN = "미정"  # 학습에 없던 낱말뿐이면 억지로 고르지 않는다.
MIN_HOLDOUT = 30  # 이보다 적은 평가는 참고용으로만 표시한다.


@dataclass(frozen=True)
class LabeledCase:
    source_id: str
    group_id: str
    text: str
    label: str
    human_approved: bool
    rights_cleared: bool
    pii_redacted: bool
    synthetic: bool = False


def _tokens(text: str) -> list[str]:
    return re.findall(r"[가-힣A-Za-z0-9]{2,}", text.lower())


def _normalized(text: str) -> str:
    return " ".join(_tokens(text))


def validate_cases(cases: list[LabeledCase]) -> None:
    if not cases:
        raise RuntimeErrorCode("사람 승인 학습 자료가 없습니다.")
    ids = set()
    for case in cases:
        if (
            not case.human_approved
            or not case.rights_cleared
            or not case.pii_redacted
            or case.synthetic
        ):
            raise RuntimeErrorCode("미승인·권리 미확인·미비식별·합성 자료는 학습할 수 없습니다.")
        if (
            case.label not in LABELS
            or not case.source_id
            or not case.group_id
            or not _tokens(case.text)
        ):
            raise RuntimeErrorCode("분류 자료 필드가 올바르지 않습니다.")
        if case.source_id in ids:
            raise RuntimeErrorCode("원본 ID가 중복됩니다.")
        ids.add(case.source_id)


class ComplaintBaseline:
    """다항 나이브 베이즈. 운영 배치 전 그룹별 독립 평가가 필요하다."""

    def __init__(self):
        self.label_counts: Counter[str] = Counter()
        self.word_counts: dict[str, Counter[str]] = defaultdict(Counter)
        self.totals: Counter[str] = Counter()
        self.vocab: set[str] = set()

    def fit(self, cases: list[LabeledCase]) -> ComplaintBaseline:
        validate_cases(cases)
        if len({c.label for c in cases}) < 2:
            raise RuntimeErrorCode("비교할 분류가 두 종류 이상 필요합니다.")
        self.__init__()
        for case in cases:
            self.label_counts[case.label] += 1
            tokens = _tokens(case.text)
            self.word_counts[case.label].update(tokens)
            self.totals[case.label] += len(tokens)
            self.vocab.update(tokens)
        return self

    def predict(self, text: str) -> tuple[str, dict[str, float]]:
        if not self.label_counts:
            raise RuntimeErrorCode("학습된 기준선이 없습니다.")
        tokens = [token for token in _tokens(text) if token in self.vocab]
        if not tokens:
            return ABSTAIN, {}
        n = sum(self.label_counts.values())
        scores = {}
        for label, count in self.label_counts.items():
            score = math.log(count / n)
            denominator = self.totals[label] + len(self.vocab)
            for token in tokens:
                score += math.log((self.word_counts[label][token] + 1) / denominator)
            scores[label] = score
        best = max(sorted(scores), key=scores.get)
        return best, scores


def evaluate_group_holdout(
    train: list[LabeledCase], holdout: list[LabeledCase]
) -> dict[str, object]:
    """그룹·원본 ID·같은 문장이 양쪽에 있으면 평가를 거부한다.

    정확도 하나로는 적은 분류(예: 응대 4건)가 묻히므로 분류별 정밀도·재현율과 macro-F1을 같이 낸다.
    """
    validate_cases(train)
    validate_cases(holdout)
    if {c.group_id for c in train} & {c.group_id for c in holdout}:
        raise RuntimeErrorCode("학습·평가 원본 그룹이 겹칩니다.")
    if {c.source_id for c in train} & {c.source_id for c in holdout}:
        raise RuntimeErrorCode("학습·평가 원본 ID가 겹칩니다.")
    if {_normalized(c.text) for c in train} & {_normalized(c.text) for c in holdout}:
        raise RuntimeErrorCode("같은 문장이 학습·평가 양쪽에 있습니다.")
    model = ComplaintBaseline().fit(train)
    confusion: dict[str, Counter[str]] = defaultdict(Counter)
    for case in holdout:
        predicted, _ = model.predict(case.text)
        confusion[case.label][predicted] += 1
    labels = sorted({c.label for c in holdout} | set(model.label_counts))
    per_label = {}
    for label in labels:
        tp = confusion[label][label]
        predicted_as = sum(row[label] for row in confusion.values())
        actual = sum(confusion[label].values())
        precision = tp / predicted_as if predicted_as else 0.0
        recall = tp / actual if actual else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_label[label] = {"precision": precision, "recall": recall, "f1": f1, "support": actual}
    scored = [v["f1"] for v in per_label.values() if v["support"]]
    correct = sum(confusion[label][label] for label in confusion)
    warnings = []
    if len(holdout) < MIN_HOLDOUT:
        warnings.append(f"평가 {len(holdout)}건: {MIN_HOLDOUT}건 미만이라 참고용입니다.")
    unseen = sorted({c.label for c in holdout} - set(model.label_counts))
    if unseen:
        warnings.append(f"학습에 없는 분류가 평가에 있습니다: {', '.join(unseen)}")
    abstained = sum(row[ABSTAIN] for row in confusion.values())
    return {
        "n_train": len(train),
        "n_holdout": len(holdout),
        "accuracy": correct / len(holdout),
        "macro_f1": sum(scored) / len(scored) if scored else 0.0,
        "per_label": per_label,
        "abstained": abstained,
        "confusion": {label: dict(row) for label, row in confusion.items()},
        "warnings": warnings,
    }
