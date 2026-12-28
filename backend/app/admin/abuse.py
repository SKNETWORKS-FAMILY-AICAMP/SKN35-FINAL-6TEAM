"""욕설 자동 감지 (판매자 화면 결정 #3: 욕설만 자동 감지, 블랙컨슈머는 관리자가 직접).

두 단계로 판단한다.
1. 사전(lexicon): 띄어쓰기·숫자·기호로 가린 변형까지 정규화한 뒤 욕설 어근을 찾는다.
2. 글자 n-gram 나이브 베이즈: 공개 데이터(2runo/Curse-detection-data, MIT)의
   학습용 70%로만 학습한 가중치(data/admin/models/abuse_nb.json).
   평가는 나머지 30%로 한다 (scripts/admin/evaluate_admin.py).
화면·DB에는 가림 처리한 문장만 남긴다.
"""

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import cache

from app.core.config import REPO_ROOT

MODEL_PATH = REPO_ROOT / "data" / "admin" / "models" / "abuse_nb.json"

# 정규화 후(공백·숫자·기호 제거, 쌍자음 유지) 찾는 어근. 일반 단어와 겹치는 짧은 어근은
# 앞뒤 조건을 붙여 오탐을 줄인다.
LEXICON = (
    "시발",
    "씨발",
    "씨빨",
    "시빨",
    "씨바",
    "시바",
    "쓰발",
    "씨팔",
    "시팔",
    "ㅅㅂ",
    "ㅆㅂ",
    "ㅅㅃ",
    "병신",
    "븅신",
    "빙신",
    "ㅂㅅ",
    "ㅄ",
    "개새",
    "개색",
    "개세끼",
    "개쉐",
    "개섀",
    "새끼",
    "쌔끼",
    "섀끼",
    "색기",
    "ㅅㄲ",
    "좆",
    "좇같",
    "ㅈ같",
    "존나",
    "졸라",
    "ㅈㄴ",
    "좃",
    "지랄",
    "ㅈㄹ",
    "닥쳐",
    "닥치",
    "꺼져",
    "엠창",
    "느금",
    "니애미",
    "니미",
    "애미",
    "애비",
    "미친놈",
    "미친년",
    "미친새",
    "미친것",
    "또라이",
    "똘아이",
    "등신",
    "찐따",
    "썅",
    "쌍놈",
    "쌍년",
    "개소리",
    "개같",
    "개빡",
    "염병",
    "빡대가리",
    "대가리",
    "주둥이",
    "아가리",
    "븅",
    "ㅗ",
)
# 공백을 지우고 찾기 때문에 "책상 두 개 새로", "서랍 한 개 색깔" 이 걸렸다 (QA 2026-12-28).
# 이런 어근은 원문에서 붙어 있을 때만 인정한다.
_SHORT_WORD_GUARD = {
    "애비",
    "애미",
    "니미",
    "대가리",
    "ㅗ",
    "븅",
    "색기",
    "개새",
    "개색",
}
_STRIP = re.compile(r"[\s\d!-/:-@\[-`{-~·•…♡♥★☆​]+")
_HANGUL_OR_JAMO = re.compile(r"[가-힣ㄱ-ㅎㅏ-ㅣ]")


def normalize(text: str) -> str:
    """시1발·씨 발·ㅅ.ㅂ 처럼 가린 변형을 붙여 쓴다."""
    return _STRIP.sub("", text.lower())


# 어근을 품은 일반 단어. 찾기 전에 지워서 오탐을 막는다(예: 전염병 → 염병).
_HARMLESS = (
    "전염병",
    "시바견",
    "시바이누",
    "개새우",
    "새끼손가락",
    "새끼발가락",
    "애비뉴",
    # PC·가구 상담에서 흔한 말이 욕설로 걸렸다 (QA 2026-12-28, 이슈 #171).
    # 기기가 꺼지는 이야기
    "자꾸꺼져",
    "갑자기꺼져",
    "계속꺼져",
    "혼자꺼져",
    "전원이꺼져",
    "컴퓨터가꺼져",
    "본체가꺼져",
    "화면이꺼져",
    "모니터가꺼져",
    "노트북이꺼져",
    "피시가꺼져",
    # 때가 닥치다
    "닥쳐서",
    "닥쳐온",
    "닥쳐옵",
    # 부품의 머리 부분
    "나사대가리",
    "못대가리",
    "볼트대가리",
    "피스대가리",
    # 그릇의 입구
    "병주둥이",
    "화병주둥이",
    "주전자주둥이",
    "컵주둥이",
    # 사람 키만 한 크기를 뜻하는 말
    "등신대",
)


# 같은 글자를 늘려 쓴 변형(시이발·개애새끼)을 되돌린다. 세 번 이상 이어지면 한 번으로.
_STRETCHED = re.compile(r"(.)\1{2,}")
# 모음만 끼워 늘린 변형(시이발 → 시발). 받침 없는 글자 뒤의 홑모음 글자를 지운다.
_FILLER = re.compile(r"(?<=[가-힣])([아어오우으이애에야여요유])\1*(?=[가-힣])")


def _unstretch(flat: str) -> str:
    """늘려 쓴 글자를 줄인 꼴. 원문은 그대로 두고 찾기에만 쓴다 (2026-12-28)."""
    return _STRETCHED.sub(r"\1", flat)


def lexicon_hits(text: str) -> list[str]:
    flat = normalize(text)
    for word in _HARMLESS:
        flat = flat.replace(word, "")
    # 늘려 쓴 변형도 함께 본다. 둘 중 하나에 걸리면 걸린 것으로 센다.
    shrunk = _unstretch(flat)
    filled = _FILLER.sub("", flat)
    hits = []
    for word in LEXICON:
        if word not in flat and word not in shrunk and word not in filled:
            continue
        # 짧거나 다른 뜻이 있는 어근은 원문에서 단어 경계가 분명할 때만 인정
        if word in _SHORT_WORD_GUARD and not re.search(rf"(^|[\s\W]){re.escape(word)}", text):
            continue
        hits.append(word)
    return hits


def ngrams(text: str, sizes=(1, 2, 3)) -> list[str]:
    flat = normalize(text)
    grams = []
    for n in sizes:
        grams.extend(flat[i : i + n] for i in range(max(len(flat) - n + 1, 0)))
    return [g for g in grams if _HANGUL_OR_JAMO.search(g)]


def train(texts: list[str], labels: list[int], *, min_count: int = 2) -> dict:
    """다항 나이브 베이즈(라플라스 평활). 결과는 JSON 으로 저장 가능한 사전."""
    counts = {0: Counter(), 1: Counter()}
    docs = Counter(labels)
    for text, label in zip(texts, labels, strict=True):
        counts[label].update(set(ngrams(text)))
    vocab = {g for g in counts[0] | counts[1] if counts[0][g] + counts[1][g] >= min_count}
    totals = {c: sum(counts[c][g] for g in vocab) for c in (0, 1)}
    v = len(vocab)
    weights = {}
    for g in vocab:
        p1 = (counts[1][g] + 1) / (totals[1] + v)
        p0 = (counts[0][g] + 1) / (totals[0] + v)
        weights[g] = round(math.log(p1 / p0), 4)
    prior = math.log(docs[1] / docs[0])
    return {"prior": prior, "weights": weights, "threshold": 0.0, "trained_on": len(texts)}


def nb_score(model: dict, text: str) -> float:
    weights = model["weights"]
    return model["prior"] + sum(weights.get(g, 0.0) for g in set(ngrams(text)))


@cache
def _model() -> dict | None:
    if not MODEL_PATH.exists():
        return None
    return json.loads(MODEL_PATH.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Detection:
    flagged: bool
    score: float
    reasons: tuple[str, ...]
    masked: str
    confidence: str = "NONE"  # HIGH: 사전 어근 확인 / REVIEW: 분류기만 걸림 → 사람 검토


def mask(text: str, hits: list[str], model: dict | None) -> str:
    """사전 어근이 걸친 글자, 또는 n-gram 가중치가 가장 큰 단어를 * 로 가린다."""
    chars = list(text)
    keep = [i for i, ch in enumerate(chars) if not _STRIP.fullmatch(ch)]
    flat = "".join(chars[i] for i in keep).lower()
    covered = set()
    for word in hits:
        for match in re.finditer(re.escape(word), flat):
            covered.update(keep[j] for j in range(match.start(), match.end()))
    if not covered and model:
        words = [(m.start(), m.end()) for m in re.finditer(r"\S+", text)]
        if words:
            start, end = max(
                words,
                key=lambda w: sum(
                    model["weights"].get(g, 0) for g in set(ngrams(text[w[0] : w[1]]))
                ),
            )
            covered.update(range(start + 1, end))
    return "".join("*" if i in covered and not ch.isspace() else ch for i, ch in enumerate(chars))


def detect(text: str, model: dict | None = None) -> Detection:
    model = model if model is not None else _model()
    hits = lexicon_hits(text)
    score = nb_score(model, text) if model else 0.0
    reasons = [f"사전:{w}" for w in hits]
    flagged = bool(hits)
    confidence = "HIGH" if hits else "NONE"
    if model and score > model.get("threshold", 0.0):
        flagged = True
        confidence = confidence if hits else "REVIEW"
        reasons.append(f"분류기:{score:.2f}")
    masked = mask(text, hits, model) if flagged else text
    return Detection(flagged, round(score, 3), tuple(reasons), masked, confidence)
