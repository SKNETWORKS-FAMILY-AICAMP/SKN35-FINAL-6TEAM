"""어드민 에이전트·RAG·욕설 감지 검증 (2026-11-23).

    backend/.venv/Scripts/python -X utf8 scripts/admin/evaluate_admin.py            # 로컬만 (과금 없음)
    backend/.venv/Scripts/python -X utf8 scripts/admin/evaluate_admin.py --openai   # OpenAI 에이전트도 평가 (과금)

1. 욕설 감지: 2runo/Curse-detection-data 5,825문장을 시드 35로 섞어 70% 학습 / 30% 평가.
   학습 70% 안에서 다시 80/20 으로 나눠 분류기 임계값을 고르고, 평가 30%는 마지막에 한 번만 쓴다.
   → data/admin/models/abuse_nb.json 저장
2. 정책 RAG: data/admin/eval/rag_eval.jsonl 16문항, 키워드만 vs 키워드+벡터(RRF) hit@1·hit@3·MRR
3. 업무 보조 분류: data/admin/eval/triage_eval.jsonl 48건(사람이 붙인 유형·팀), 로컬 규칙 vs OpenAI
결과: data/admin/eval/results.json, docs/admin/검증/어드민_검증_리포트.md
"""

import argparse
import json
import random
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.admin import abuse, agents, llm, policy_rag, store

DATA = ROOT / "data" / "admin"
REPORT = ROOT / "docs" / "admin" / "검증" / "어드민_검증_리포트.md"


def prf(pred, gold) -> dict:
    tp = sum(p and g for p, g in zip(pred, gold, strict=True))
    fp = sum(p and not g for p, g in zip(pred, gold, strict=True))
    fn = sum((not p) and g for p, g in zip(pred, gold, strict=True))
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    accuracy = sum(p == g for p, g in zip(pred, gold, strict=True)) / len(gold)
    return {
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "f1": round(f1, 3),
        "accuracy": round(accuracy, 3),
    }


# ---------- 1. 욕설 ----------


def evaluate_abuse() -> dict:
    rows = []
    for line in (
        (DATA / "raw" / "curse_detection_2runo.txt")
        .read_text(encoding="utf-8")
        .splitlines()
    ):
        text, _, label = line.rpartition("|")
        if label in ("0", "1") and text.strip():
            rows.append((text, int(label)))
    random.Random(35).shuffle(rows)
    cut = int(len(rows) * 0.7)
    train, test = rows[:cut], rows[cut:]
    inner_cut = int(len(train) * 0.8)
    inner, valid = train[:inner_cut], train[inner_cut:]
    model = abuse.train([t for t, _ in inner], [l for _, l in inner])
    best = None
    for threshold in [x / 2 for x in range(-4, 13)]:
        pred = [
            abuse.nb_score(model, t) > threshold or bool(abuse.lexicon_hits(t))
            for t, _ in valid
        ]
        score = prf(pred, [l for _, l in valid])["f1"]
        if best is None or score > best[0]:
            best = (score, threshold)
    final = abuse.train([t for t, _ in train], [l for _, l in train])
    final["threshold"] = best[1]
    final["data"] = "2runo/Curse-detection-data@ff24162 train 70% (seed 35)"
    path = DATA / "models" / "abuse_nb.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(final, ensure_ascii=False), encoding="utf-8")
    gold = [l for _, l in test]
    lexicon = [bool(abuse.lexicon_hits(t)) for t, _ in test]
    nb = [abuse.nb_score(final, t) > best[1] for t, _ in test]
    combo = [a or b for a, b in zip(lexicon, nb, strict=True)]
    misses = [t for (t, l), p in zip(test, combo, strict=True) if l and not p][:6]
    false_alarms = [t for (t, l), p in zip(test, combo, strict=True) if p and not l][:6]
    return {
        "dataset": {
            "total": len(rows),
            "positive": sum(l for _, l in rows),
            "train": len(train),
            "test": len(test),
        },
        "threshold": best[1],
        "lexicon_only": prf(lexicon, gold),
        "classifier_only": prf(nb, gold),
        "lexicon_plus_classifier": prf(combo, gold),
        "examples": {
            "missed": [abuse.mask(t, abuse.lexicon_hits(t), final) for t in misses],
            "false_alarm": [
                abuse.mask(t, abuse.lexicon_hits(t), final) for t in false_alarms
            ],
        },
        "model_vocab": len(final["weights"]),
    }


# ---------- 2. RAG ----------


def _company_db() -> tuple:
    folder = Path(tempfile.mkdtemp())
    connection = store.connect(folder / "eval.sqlite3")
    store.init_schema(connection)
    docs = json.loads(
        (DATA / "seed" / "company_documents.json").read_text(encoding="utf-8")
    )["buildwise-demo"]
    for doc in docs:
        doc_id = connection.execute(
            "INSERT INTO admin_documents (title, kind, content, updated_at) VALUES (?, ?, ?, ?)",
            (doc["title"], doc["kind"], doc["content"], store.now()),
        ).lastrowid
        policy_rag.index_document(connection, doc_id)
    return connection


def _hit(evidence, expect: list[str]) -> bool:
    for item in expect:
        if item.startswith("doc:"):
            if evidence.title.startswith(item[4:]):
                return True
        elif evidence.chunk_key.startswith(item):
            return True
    return False


def evaluate_rag() -> dict:
    questions = [
        json.loads(line)
        for line in (DATA / "eval" / "rag_eval.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line
    ]
    results = {}
    original = policy_rag._embedder
    for mode in ("keyword", "hybrid"):
        if mode == "keyword":
            policy_rag._embedder = lambda: None
        else:
            policy_rag._embedder = original
        policy_rag.public_points.cache_clear()
        policy_rag._company_cache.clear()
        connection = _company_db()
        ranks, details = [], []
        for q in questions:
            hits = policy_rag.retrieve(connection, q["query"], limit=5)
            rank = next(
                (i + 1 for i, h in enumerate(hits) if _hit(h, q["expect"])), None
            )
            ranks.append(rank)
            details.append(
                {
                    "query": q["query"],
                    "rank": rank,
                    "top1": hits[0].title if hits else None,
                }
            )
        connection.close()
        n = len(questions)
        results[mode] = {
            "hit@1": round(sum(r == 1 for r in ranks) / n, 3),
            "hit@3": round(sum(r is not None and r <= 3 for r in ranks) / n, 3),
            "mrr": round(sum(1 / r for r in ranks if r) / n, 3),
            "details": details,
        }
    policy_rag._embedder = original
    return results


# ---------- 3. 업무 보조 분류 ----------


def _classify(case: dict, connection_factory, provider: str) -> dict:
    import os

    os.environ["BUILDWISE_ADMIN_AGENT_PROVIDER"] = provider
    connection = connection_factory()
    try:
        consultation = {
            "purpose": "고객센터 문의",
            "requirements": {},
            "status": "IN_PROGRESS",
        }
        messages = [{"role": "user", "content": case["text"]}]
        started = time.perf_counter()
        handoff, handoff_by = agents.handoff_agent(consultation, messages, None)
        triage, cited, triage_by = agents.triage_agent(connection, handoff)
        return {
            "text": case["text"],
            "gold": (case["type"], case["team"]),
            "pred": (triage["type"], triage["department"]),
            "priority": triage["priority"],
            "by": triage_by,
            "handoff_by": handoff_by,
            "cited": len(cited),
            "seconds": round(time.perf_counter() - started, 2),
        }
    finally:
        connection.close()


def evaluate_triage(use_openai: bool) -> dict:
    cases = [
        json.loads(line)
        for line in (DATA / "eval" / "triage_eval.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line
    ]
    base = _company_db()
    path = base.execute("PRAGMA database_list").fetchone()[2]
    base.close()
    factory = lambda: store.connect(Path(path))
    providers = ["local"] + (["openai"] if use_openai else [])
    results = {}
    for provider in providers:
        workers = 4 if provider == "openai" else 1
        with ThreadPoolExecutor(workers) as pool:
            outputs = list(
                pool.map(
                    lambda c, provider=provider: _classify(c, factory, provider), cases
                )
            )
        n = len(outputs)
        type_ok = sum(o["pred"][0] == o["gold"][0] for o in outputs)
        team_ok = sum(o["pred"][1] == o["gold"][1] for o in outputs)
        confusion = Counter(
            f"{o['gold'][0]}→{o['pred'][0]}"
            for o in outputs
            if o["pred"][0] != o["gold"][0]
        )
        results[provider] = {
            "cases": n,
            "type_accuracy": round(type_ok / n, 3),
            "team_accuracy": round(team_ok / n, 3),
            "fallbacks": sum(
                not o["by"].startswith(provider if provider == "openai" else "local")
                for o in outputs
            ),
            "cited_rate": round(sum(o["cited"] > 0 for o in outputs) / n, 3),
            "avg_seconds": round(sum(o["seconds"] for o in outputs) / n, 2),
            "confusion": dict(confusion.most_common()),
            "wrong": [
                {"text": o["text"], "gold": o["gold"], "pred": o["pred"]}
                for o in outputs
                if o["pred"] != o["gold"]
            ],
            "model": next(
                (o["by"] for o in outputs if o["by"].startswith("openai")), None
            )
            if provider == "openai"
            else "local-rules",
        }
    return results


def write_report(result: dict) -> None:
    a, r, t = result["abuse"], result["rag"], result["triage"]
    lines = [
        "# 어드민 검증 리포트",
        "",
        f"> 실행: {result['run_at']} · 스크립트 `scripts/admin/evaluate_admin.py` · 원자료 출처는 `data/admin/sources/approved_sources.json`",
        "",
        "## 1. 욕설 자동 감지",
        "",
        f"- 데이터: 2runo/Curse-detection-data (MIT, 커밋 ff24162) {a['dataset']['total']:,}문장 중 욕설 {a['dataset']['positive']:,}문장",
        f"- 나눔: 시드 35로 섞어 학습 {a['dataset']['train']:,} / 평가 {a['dataset']['test']:,}. 임계값({a['threshold']})은 학습 데이터 안의 검증 20%로만 골랐다.",
        "",
        "| 방식 | 정밀도 | 재현율 | F1 | 정확도 |",
        "|---|---|---|---|---|",
    ]
    for name, key in (
        ("사전만", "lexicon_only"),
        ("분류기만", "classifier_only"),
        ("사전 + 분류기 (운영)", "lexicon_plus_classifier"),
    ):
        m = a[key]
        lines.append(
            f"| {name} | {m['precision']} | {m['recall']} | {m['f1']} | {m['accuracy']} |"
        )
    lines += [
        "",
        "- 운영: 사전에 걸리면 **욕설 감지(HIGH)**, 분류기에만 걸리면 **욕설 의심·검토 필요(REVIEW)** 로 나눠 표시한다. 차단은 언제나 관리자가 결정한다.",
        "- 놓친 예(가림 처리): " + " / ".join(a["examples"]["missed"][:3]),
        "- 잘못 잡은 예(가림 처리): " + " / ".join(a["examples"]["false_alarm"][:3]),
        "",
        "## 2. 정책 RAG 검색",
        "",
        "- 근거: 전자상거래법·소비자기본법(위키문헌 고정 판) 33문단, 삼성 SSD 보증 9문단, 고객 상담 쪽 제조사 규격 문서, 빌드와이즈 내부 문서 4개",
        "- 평가: 16문항, 정답 출처가 상위 몇 번째에 나오는지",
        "",
        "| 방식 | hit@1 | hit@3 | MRR |",
        "|---|---|---|---|",
    ]
    for mode, label in (("keyword", "키워드만"), ("hybrid", "키워드 + 벡터 (운영)")):
        lines.append(
            f"| {label} | {r[mode]['hit@1']} | {r[mode]['hit@3']} | {r[mode]['mrr']} |"
        )
    misses = [
        d["query"] for d in r["hybrid"]["details"] if not d["rank"] or d["rank"] > 3
    ]
    lines += [
        "",
        f"- 운영 방식에서 3위 안에 못 찾은 질문: {', '.join(misses) if misses else '없음'}",
        "",
        "## 3. 업무 보조 에이전트 분류 (유형 · 담당 팀)",
        "",
        "- 평가셋: 사람이 유형·팀을 붙인 가상 문의 48건(시나리오 문장과 겹치지 않게 새로 작성, 유형별 8~10건)",
        "",
        "| 에이전트 | 유형 정확도 | 팀 정확도 | 근거 인용률 | 대체(로컬) 횟수 | 평균 처리 시간 |",
        "|---|---|---|---|---|---|",
    ]
    for provider, label in (("local", "로컬 규칙"), ("openai", "OpenAI")):
        if provider in t:
            m = t[provider]
            lines.append(
                f"| {label} ({m['model']}) | {m['type_accuracy']} | {m['team_accuracy']} | {m['cited_rate']} | {m['fallbacks']} | {m['avg_seconds']}초 |"
            )
    for provider in t:
        if t[provider]["confusion"]:
            lines.append(
                f"- {provider} 주요 오분류: "
                + ", ".join(
                    f"{k} {v}건" for k, v in list(t[provider]["confusion"].items())[:5]
                )
            )
    lines += [
        "",
        "## 4. 한계",
        "",
        "- 분류 평가셋은 가상 문의라 실제 고객 말투보다 깔끔하다. 실제 상담 로그가 쌓이면 다시 평가해야 한다.",
        "- 소비자분쟁해결기준(공정위 고시)의 품목별 기준표는 공개 정적 원문을 찾지 못해 넣지 못했다(manifest 거절 목록 참고).",
        "- 욕설 데이터는 커뮤니티 댓글이라 고객센터 문장과 분포가 다르다.",
    ]
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--openai", action="store_true", help="OpenAI 에이전트도 평가 (과금 발생)"
    )
    args = parser.parse_args()
    if args.openai and llm.provider() != "openai":
        print("OPENAI_API_KEY 가 없어 OpenAI 평가를 할 수 없습니다.")
        return 1
    result = {"run_at": datetime.now().strftime("%Y-%m-%d %H:%M")}
    print("1/3 욕설 감지 ...")
    result["abuse"] = evaluate_abuse()
    print("   ", result["abuse"]["lexicon_plus_classifier"])
    print("2/3 정책 RAG ...")
    result["rag"] = evaluate_rag()
    print(
        "   ",
        {
            k: {m: v[m] for m in ("hit@1", "hit@3", "mrr")}
            for k, v in result["rag"].items()
        },
    )
    print("3/3 업무 보조 분류 ...")
    result["triage"] = evaluate_triage(args.openai)
    previous_path = DATA / "eval" / "results.json"
    if not args.openai and previous_path.exists():
        # OpenAI 평가는 과금되므로, 다시 돌리지 않았으면 직전 결과를 그대로 싣는다(실행 시각 표시).
        previous = json.loads(previous_path.read_text(encoding="utf-8"))
        old = previous.get("triage", {}).get("openai")
        if old:
            old.setdefault("reused_from", previous.get("run_at"))
            result["triage"]["openai"] = old
    print(
        "   ",
        {
            k: (v["type_accuracy"], v["team_accuracy"])
            for k, v in result["triage"].items()
        },
    )
    (DATA / "eval" / "results.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    write_report(result)
    print(f"리포트 → {REPORT.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
