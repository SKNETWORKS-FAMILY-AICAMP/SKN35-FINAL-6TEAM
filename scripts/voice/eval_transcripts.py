"""받아쓴 글 처리 방식(A1~A4)을 같은 문장으로 비교합니다. 실험 A·D 의 도구입니다.

방식
- A1: 받아쓴 글 그대로(지금 상담으로 가는 글)
- L : 기존 LLM 교정만(gpt-4.1-mini, 숫자 검사)
- A2: 규칙 정규화
- A3: 규칙 정규화 + 카탈로그 연결 + 확인 질문
- A4a: LLM 교정을 매번 먼저 + A3
- A4b: A3 에서 확인이 필요할 때만 LLM 교정
정답 판정은 엔진의 추출기를 쓰지 않습니다. 정답 상품의 모델 번호·접미사가 결과 글에 그대로 있는지 따로 봅니다.

실행(저장소 루트, 카탈로그는 공용 DB 를 읽기만 함. L·A4 는 .env 의 OPENAI_API_KEY, 비용 있음):
  PYTHONPATH=backend uv run --directory backend --frozen python ../scripts/voice/eval_transcripts.py \
      --set ../data/voice_eval/hardware_test.jsonl --configs A1,A2,A3 --out ../../voice-eval-runs/eval_hw_test.json
  인테리어: --domain interior --company 2026113001 --set ../data/voice_eval/interior_test.jsonl
  합성음 받아쓰기를 더하려면 --extra ../../voice-eval-runs/synth_stt.jsonl (id, text 줄). 결과 원본은 저장소 밖에 둡니다
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import time
from collections import defaultdict
from pathlib import Path

from app.voice.check import check_transcript
from app.voice.correction import CorrectionService, CorrectionSettings, OpenAICorrector
from app.voice.normalize import normalize
from app.voice.profile import voice_profile

ALL = ("A1", "L", "A2", "A3", "A4a", "A4b")
_EXTRA_SUFFIX = r"(?!\s*(?:Ti|SUPER|XTX|XT|X3D|GRE|KF|K|F|X)(?![A-Za-z]))"


def core(display: str, kind: str) -> str:
    """정답 상품에서 결과 글에 꼭 있어야 하는 부분(브랜드·접두어를 뺀 번호와 접미사)."""
    if kind == "gpu":
        return re.sub(r"^(RTX|GTX|RX|Arc)\s+", "", display)
    if kind == "cpu":
        value = re.sub(r"^(Core Ultra \d|Ryzen \d|Core)\s+", "", display)
        return re.sub(r"^i\d-", "", value)
    if kind in ("storage", "cooler", "case"):
        return re.sub(r"\s+chromax\.black$", "", display.split(" ", 1)[1])
    return display


def core_pattern(text: str) -> re.Pattern[str]:
    parts: list[str] = []
    for i, ch in enumerate(text):
        if ch == " ":
            parts.append(r"\s*")
            continue
        if i and text[i - 1] != " " and (text[i - 1].isdigit() != ch.isdigit()):
            parts.append(r"\s*-?\s*")
        parts.append(re.escape(ch))
    return re.compile(
        r"(?<![0-9A-Za-z])" + "".join(parts) + r"(?![0-9A-Za-z])" + _EXTRA_SUFFIX, re.I
    )


def _plain(text: str) -> str:
    return re.sub(r"[\s.,!?~\-]", "", text).lower()


def cer(output: str, reference: str) -> float:
    """정답 글 대비 글자 오류율. 띄어쓰기·문장부호·대소문자는 보지 않습니다."""
    a, b = _plain(output), _plain(reference)
    if not b:
        return 0.0
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1] / len(b)


def display_of(family: str, kind: str) -> str:
    if kind == "gpu":
        return re.sub(r"^(GeForce|Radeon)\s+", "", family)
    return family


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, round(q * len(ordered) + 0.5))
    return ordered[min(rank, len(ordered)) - 1]


def load_variants(path: Path, extra: Path | None) -> list[dict]:
    items = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    by_id = {item["id"]: item for item in items}
    rows = [
        {"item": item, "stt": text, "source": "written"} for item in items for text in item["stt"]
    ]
    if extra and extra.exists():
        for line in extra.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            if record["id"] in by_id and record.get("text"):
                source = record.get("source", "synthetic")
                rows.append({"item": by_id[record["id"]], "stt": record["text"], "source": source})
    return rows


def make_corrector(profile):
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        from dotenv import dotenv_values

        key = dotenv_values(Path(__file__).resolve().parents[2] / ".env").get("OPENAI_API_KEY")
    model = os.environ.get("BUILDWISE_STT_CORRECTION_MODEL", "gpt-4.1-mini")
    settings = CorrectionSettings(provider="openai", model=model, openai_key=key or "")
    service = CorrectionService(settings, OpenAICorrector(settings))
    terms = profile.correction_terms()
    counter = {"n": 0}

    def correct(text: str) -> str | None:
        counter["n"] += 1
        result = service.correct(f"eval-{counter['n']}", text, terms)
        return result.text if result.corrected else None

    return correct, counter


def run(config: str, row: dict, profile, company: int, corrector) -> dict:
    text = row["stt"]
    started = time.perf_counter()
    links: list[str] = []
    variants: list[set[str]] = []
    candidates: list[str] = []
    confirm = False
    llm_calls = 0
    if config == "A1":
        output = text
    elif config == "L":
        fixed = corrector(text)
        llm_calls = 1
        output = fixed or text
    elif config == "A2":
        output = normalize(text, profile.lexicon(profile.catalog(company))).text
    else:
        mode = {"A3": "off", "A4a": "always", "A4b": "gated"}[config]
        result = check_transcript(
            text, profile, company, correct=corrector if mode != "off" else None, mode=mode
        )
        output = result.text
        links = [m.families[0].name for m in result.linked if m.status == "linked"]
        variants = [{f.name for f in m.families} for m in result.linked if m.status == "variants"]
        confirm = result.confirm is not None
        if confirm:
            candidates = [o.label for o in result.confirm.options]
        llm_calls = int(result.llm in ("used", "unchanged"))
    elapsed = (time.perf_counter() - started) * 1000
    return score(row, output, links, variants, confirm, candidates, elapsed, llm_calls)


def _as_spoken(item: dict) -> dict:
    """받아쓰기 오류 문항(stt_error)은 사람이 쓴 변형에만 오류가 있습니다. 합성음·실제 목소리는 바르게
    읽은 소리를 받아쓴 것이라, 정답은 뜻한 상품(meant)이고 기대 처리는 연결입니다."""
    if not any(m.get("meant") for m in item["mentions"]):
        return item
    mentions = [
        {"kind": m["kind"], "family": m["meant"]} if m.get("meant") else m for m in item["mentions"]
    ]
    return {**item, "mentions": mentions, "expect": "link"}


def score(row, output, links, variants, confirm, candidates, elapsed, llm_calls) -> dict:
    item = row["item"] if row["source"] == "written" else _as_spoken(row["item"])
    gold = [m for m in item["mentions"] if m.get("family")]
    gold_names = {m["family"] for m in gold}
    correct_names = sum(
        bool(core_pattern(core(display_of(m["family"], m["kind"]), m["kind"])).search(output))
        for m in gold
    )
    expect = item["expect"]
    linked = set(links)
    gold_variants = [set(m["variants"]) for m in item["mentions"] if m.get("variants")]
    false_links = sorted(linked - gold_names)
    if expect == "link":
        handled = linked == gold_names and not confirm
    elif expect == "variants":
        handled = not confirm and all(v in variants for v in gold_variants) and linked <= gold_names
    elif expect == "confirm":
        handled = confirm and not false_links
    else:
        handled = not confirm and not linked
    meant = [m["meant"] for m in item["mentions"] if m.get("meant")]
    meant_offered = None
    if meant:
        offered = {display_of(m, "gpu") for m in meant} | set(meant)
        meant_offered = bool(offered & set(candidates))
    keep = item.get("keep", [])
    kept = sum(any(alt.lower() in output.lower() for alt in group) for group in keep)
    terms = item.get("terms", [])
    term_hits = sum(term in output for term in terms)
    return {
        "id": item["id"],
        "type": item["type"],
        "expect": expect,
        "source": row["source"],
        "stt": row["stt"],
        "output": output,
        "gold_mentions": len(gold),
        "names_correct": correct_names,
        "handled": handled,
        "false_links": false_links,
        "links": len(linked),
        "confirm": confirm,
        "candidates": candidates,
        "meant_offered": meant_offered,
        "keep_total": len(keep),
        "keep_hit": kept,
        "terms_total": len(terms),
        "terms_hit": term_hits,
        "ms": round(elapsed, 2),
        "llm_calls": llm_calls,
        "cer": round(cer(output, item["reference"]), 4),
    }


def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    gold = sum(r["gold_mentions"] for r in rows)
    confirm_expected = [r for r in rows if r["expect"] == "confirm"]
    other = [r for r in rows if r["expect"] != "confirm"]
    offered = [r["meant_offered"] for r in rows if r["meant_offered"] is not None]
    ms = [r["ms"] for r in rows]
    return {
        "variants": n,
        "items": len({r["id"] for r in rows}),
        "model_name_accuracy": round(sum(r["names_correct"] for r in rows) / gold, 3)
        if gold
        else None,
        "gold_mentions": gold,
        "handled_as_expected": round(sum(r["handled"] for r in rows) / n, 3),
        "false_link_rows": sum(bool(r["false_links"]) for r in rows),
        # 연결한 상품 가운데 틀린 비율(False Match Rate). 연결이 없으면 None.
        "false_match_rate": round(
            sum(len(r["false_links"]) for r in rows) / sum(r["links"] for r in rows), 3
        )
        if sum(r["links"] for r in rows)
        else None,
        "links": sum(r["links"] for r in rows),
        "confirm_rate": round(sum(r["confirm"] for r in rows) / n, 3),
        "confirm_recall": round(
            sum(r["confirm"] for r in confirm_expected) / len(confirm_expected), 3
        )
        if confirm_expected
        else None,
        "unneeded_confirm": sum(r["confirm"] for r in other),
        "meant_offered": f"{sum(offered)}/{len(offered)}" if offered else None,
        "keep_rate": round(
            sum(r["keep_hit"] for r in rows) / max(1, sum(r["keep_total"] for r in rows)), 3
        ),
        "term_rate": round(
            sum(r["terms_hit"] for r in rows) / max(1, sum(r["terms_total"] for r in rows)), 3
        ),
        "ms_p50": percentile(ms, 0.5),
        "ms_p95": percentile(ms, 0.95),
        "ms_max": max(ms) if ms else None,
        "llm_calls": sum(r["llm_calls"] for r in rows),
        "cer_mean": round(statistics.fmean(r["cer"] for r in rows), 3) if rows else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", required=True, type=Path)
    parser.add_argument("--domain", default="hardware")
    parser.add_argument("--company", type=int, default=1)
    parser.add_argument("--configs", default="A1,A2,A3")
    parser.add_argument("--extra", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    profile = voice_profile(args.domain)
    index = profile.catalog(args.company)
    print(f"catalog={index.status} families={len(index.families)} version={profile.version}")
    rows = load_variants(args.set, args.extra)
    configs = [c for c in args.configs.split(",") if c]
    corrector = counter = None
    if any(c in ("L", "A4a", "A4b") for c in configs):
        corrector, counter = make_corrector(profile)
    results: dict[str, list[dict]] = {}
    for config in configs:
        results[config] = [run(config, row, profile, args.company, corrector) for row in rows]

    report = {"set": str(args.set), "domain": args.domain, "catalog": index.status, "configs": {}}
    header = (
        "방식",
        "변형",
        "모델명 일치",
        "기대대로 처리",
        "잘못 확정",
        "확인 비율",
        "확인 재현",
        "불필요 확인",
        "필수 정보",
        "용어",
        "CER",
        "p50 ms",
        "p95 ms",
        "LLM 호출",
    )
    print("| " + " | ".join(header) + " |")
    print("|" + "---|" * len(header))
    for config, config_rows in results.items():
        overall = summarize(config_rows)
        by_source = {}
        for source in sorted({r["source"] for r in config_rows}):
            by_source[source] = summarize([r for r in config_rows if r["source"] == source])
        by_type = defaultdict(list)
        for r in config_rows:
            by_type[r["type"]].append(r)
        report["configs"][config] = {
            "overall": overall,
            "by_source": by_source,
            "by_type": {t: summarize(rs) for t, rs in by_type.items()},
            "rows": config_rows,
        }
        lines = [(config, overall)]
        if len(by_source) > 1:
            lines += [(f"{config}·{source}", summary) for source, summary in by_source.items()]
        for name, o in lines:
            print(
                f"| {name} | {o['variants']} | {o['model_name_accuracy']} | {o['handled_as_expected']} | "
                f"{o['false_link_rows']} | {o['confirm_rate']} | {o['confirm_recall']} | "
                f"{o['unneeded_confirm']} | {o['keep_rate']} | {o['term_rate']} | {o['cer_mean']} | "
                f"{o['ms_p50']} | {o['ms_p95']} | {o['llm_calls']} |"
            )
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"saved {args.out}")
    if counter:
        print(f"llm requests: {counter['n']}")


if __name__ == "__main__":
    main()
