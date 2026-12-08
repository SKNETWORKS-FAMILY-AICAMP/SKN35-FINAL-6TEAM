"""겨루기 결과를 채점합니다(노트북). 규칙은 SCORING.md 를 그대로 따릅니다.

    PYTHONUTF8=1 backend/.venv/Scripts/python.exe voice-tts/eval/score.py --asr <받은 asr 폴더> \
        --kss-meta C:/dev/buildwise-voice-data/kss_meta.jsonl \
        --qa C:/dev/buildwise-voice-data/eval/qa_sentences.jsonl --out <결과 폴더>

- 정답 글: KSS 는 expanded_script, 도메인 개발용과 잘림 시험은 원문(written)
- 정답과 받아쓰기를 spoken.ts 의 line 모드로 전부 한글 글로 바꾸고, 그래도 남은 영문 낱말은 사전의 여러 낱말 항목에서
  뽑은 낱말 읽기로, 거기에도 없으면 알파벳 이름으로 바꾼다. 그 뒤 한글, 영문, 숫자만 남겨 글자 단위로 비교한다
- 결과: summary.json, summary.md(표), items.jsonl(문장별 값). 문장별 값에는 평가 글이 들어가므로 저장소 밖에 둔다
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SPOKEN = ROOT / "voice-tts/eval/spoken.ts"
DICTIONARY = ROOT / "voice-tts/eval/sets/dictionary.json"
SEED = 20261208
RESAMPLES = 10_000
END_RATIO_LIMIT = 0.10
FAST_CHARS_PER_SECOND = 9.0
ORIGINAL = "kss-original"
BASELINE = "marin"
KEEP = re.compile(r"[^0-9A-Za-z가-힣ㄱ-ㅎㅏ-ㅣ]")
HAS_NAME_OR_NUMBER = re.compile(r"[0-9A-Za-z]")
LATIN_WORD = re.compile(r"[A-Za-z]+")
LETTERS = dict(
    zip(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
        [
            "에이",
            "비",
            "씨",
            "디",
            "이",
            "에프",
            "지",
            "에이치",
            "아이",
            "제이",
            "케이",
            "엘",
            "엠",
            "엔",
            "오",
            "피",
            "큐",
            "알",
            "에스",
            "티",
            "유",
            "브이",
            "더블유",
            "엑스",
            "와이",
            "제트",
        ],
        strict=True,
    )
)

Converter = Callable[[dict[str, tuple[str, str]]], dict[str, str]]


def normalize(text: str) -> str:
    return KEEP.sub("", text)


def word_readings(entries: list[dict]) -> dict[str, str]:
    """여러 낱말 사전 항목을 낱말끼리 짝지어 영문 낱말 하나의 읽기를 뽑는다('80 PLUS' 팔십 플러스 에서 PLUS 플러스).

    읽기가 둘 이상으로 갈리는 낱말은 쓰지 않는다.
    """
    found: dict[str, set[str]] = defaultdict(set)
    for entry in entries:
        written, spoken = entry["text"].split(), entry["spoken"].split()
        if len(written) != len(spoken):
            continue
        for w, s in zip(written, spoken, strict=True):
            if LATIN_WORD.fullmatch(w):
                found[w.lower()].add(s)
    return {w: next(iter(s)) for w, s in found.items() if len(s) == 1}


def spell_latin(text: str, words: dict[str, str]) -> str:
    """spoken.ts 가 바꾸지 못하고 남긴 영문 낱말을 사전 낱말 읽기나 알파벳 이름으로 바꾼다."""

    def replace(match: re.Match) -> str:
        word = match.group(0)
        return words.get(word.lower()) or "".join(LETTERS[c] for c in word.upper())

    return LATIN_WORD.sub(replace, text)


def canon(text: str, words: dict[str, str]) -> str:
    return normalize(spell_latin(text, words))


def load_words(path: Path = DICTIONARY) -> dict[str, dict[str, str]]:
    return {
        domain: word_readings(entries)
        for domain, entries in json.loads(path.read_text(encoding="utf-8")).items()
    }


def edit_distance(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def tail_missing(ref: str, hyp: str) -> bool:
    """정답 마지막 두 글자가 받아쓰기 마지막 여섯 글자 안에 없으면 끝말 빠짐 후보."""
    return len(ref) >= 2 and ref[-2:] not in hyp[-6:]


def read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def node_converter(work: Path) -> Converter:
    """spoken.ts 를 한 번 불러 여러 글을 전부 한글 글로 바꾼다. 빈 글은 결과에 없어서 빈 문자열로 둔다."""

    def convert(texts: dict[str, tuple[str, str]]) -> dict[str, str]:
        source, target = work / "spoken-in.jsonl", work / "spoken-out.jsonl"
        lines = [
            json.dumps({"id": k, "text": t, "domain": d, "mode": "line"}, ensure_ascii=False)
            for k, (t, d) in texts.items()
        ]
        source.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
        subprocess.run(
            ["node", str(SPOKEN), str(source), str(DICTIONARY), str(target)],
            cwd=ROOT,
            check=True,
            capture_output=True,
        )
        result = {row["id"]: row["korean"] for row in read_jsonl(target)}
        source.unlink()
        target.unlink()
        return {key: result.get(key, "") for key in texts}

    return convert


def load_refs(kss_meta: Path, splits: Path, dev: Path, qa: Path | None) -> dict[str, dict]:
    refs: dict[str, dict] = {}
    heldout = set(json.loads(splits.read_text(encoding="utf-8"))["heldout"])
    for row in read_jsonl(kss_meta):
        if row["id"] in heldout:
            refs[f"kss{row['id']:05d}"] = {
                "set": "kss",
                "written": row["expanded"],
                "domain": "hardware",
            }
    for row in read_jsonl(dev):
        for form in ("server", "korean"):
            refs[f"{row['id']}.{form}"] = {
                "set": "dev",
                "written": row["written"],
                "domain": row.get("domain", "hardware"),
            }
    if qa is not None:
        for row in read_jsonl(qa):
            refs[row["id"]] = {
                "set": "qa",
                "written": row["written"],
                "domain": row.get("domain", "hardware"),
            }
    return refs


def group_of(record: dict) -> str:
    if record["set"] == "dev":
        return "dev." + record["item"].rsplit(".", 1)[1]
    return record["set"]


def token_readings(
    refs: dict[str, dict],
    items: set[str],
    convert: Converter,
    words: dict[str, dict[str, str]],
) -> dict[str, list[tuple[str, str]]]:
    """도메인과 잘림 시험 문장의 영문이나 숫자가 든 어절마다 (어절, 그 자리의 전부 한글 읽기).

    문장 앞에서부터 그 어절까지 바꾼 글에서 바로 앞 어절까지 바꾼 글을 떼어 문맥 속 읽기를 얻는다.
    앞부분이 그대로 이어지지 않으면 어절 하나만 바꾼 읽기를 쓴다.
    """
    texts: dict[str, tuple[str, str]] = {}
    plan: dict[str, list[int]] = {}
    for item in items:
        ref = refs[item]
        if ref["set"] == "kss":
            continue
        tokens = ref["written"].split()
        wanted = [k for k, token in enumerate(tokens) if HAS_NAME_OR_NUMBER.search(token)]
        if not wanted:
            continue
        plan[item] = wanted
        for k in wanted:
            texts[f"p|{item}|{k}"] = (" ".join(tokens[: k + 1]), ref["domain"])
            texts[f"w|{item}|{k}"] = (tokens[k], ref["domain"])
            if k:
                texts[f"p|{item}|{k - 1}"] = (" ".join(tokens[:k]), ref["domain"])
    korean = convert(texts) if texts else {}
    readings: dict[str, list[tuple[str, str]]] = {}
    for item, wanted in plan.items():
        tokens = refs[item]["written"].split()
        vocab = words.get(refs[item]["domain"], {})
        pairs = []
        for k in wanted:
            whole = canon(korean[f"p|{item}|{k}"], vocab)
            before = canon(korean[f"p|{item}|{k - 1}"], vocab) if k else ""
            reading = (
                whole[len(before) :]
                if whole.startswith(before) and len(whole) > len(before)
                else ""
            )
            pairs.append((tokens[k], reading or canon(korean[f"w|{item}|{k}"], vocab)))
        readings[item] = pairs
    return readings


def score_records(
    records: list[dict],
    refs: dict[str, dict],
    convert: Converter,
    words: dict[str, dict[str, str]] | None = None,
) -> list[dict]:
    words = load_words() if words is None else words
    used = {r["item"] for r in records if r["item"] in refs}
    texts = {f"r|{item}": (refs[item]["written"], refs[item]["domain"]) for item in used}
    for n, record in enumerate(records):
        if record["item"] in refs:
            texts[f"h|{n}"] = (record.get("hyp", ""), refs[record["item"]]["domain"])
    korean = convert(texts)
    readings = token_readings(refs, used, convert, words)
    rows = []
    for n, record in enumerate(records):
        if record["item"] not in refs:
            continue
        vocab = words.get(refs[record["item"]]["domain"], {})
        ref = canon(korean[f"r|{record['item']}"], vocab)
        hyp = canon(korean[f"h|{n}"], vocab)
        edits = edit_distance(ref, hyp)
        seconds = float(record.get("seconds") or 0)
        energy = float(record.get("end_ratio", 0)) > END_RATIO_LIMIT
        missing = tail_missing(ref, hyp)
        misread = [
            token
            for token, reading in readings.get(record["item"], [])
            if reading and reading not in hyp
        ]
        rows.append(
            {
                "label": record["label"],
                "group": group_of(record),
                "item": record["item"],
                "seed": int(record.get("seed", 1)),
                "chars": len(ref),
                "edits": edits,
                "cer": round(edits / len(ref), 4) if ref else 0.0,
                "tail_missing": missing,
                "end_energy": energy,
                "truncation": missing or energy,
                "fast": bool(seconds) and len(ref) / seconds > FAST_CHARS_PER_SECOND,
                "misread": misread,
                "names": len(readings.get(record["item"], [])),
                "sim": record.get("sim_orig") if record["set"] == "kss" else record.get("sim_ref"),
                "synth_ms": record.get("synth_ms"),
                "seconds": seconds,
                "path": record.get("path"),
                "hyp": record.get("hyp", ""),
            }
        )
    return rows


def aggregate(rows: list[dict]) -> dict:
    chars = sum(r["chars"] for r in rows)
    sims = [r["sim"] for r in rows if r["sim"] is not None]
    times = [r["synth_ms"] for r in rows if r["synth_ms"] is not None]
    rtf = [
        r["synth_ms"] / 1000 / r["seconds"]
        for r in rows
        if r["synth_ms"] is not None and r["seconds"]
    ]
    return {
        "n": len(rows),
        "cer": round(sum(r["edits"] for r in rows) / chars, 4) if chars else None,
        "truncation": sum(r["truncation"] for r in rows),
        "tail_missing": sum(r["tail_missing"] for r in rows),
        "end_energy": sum(r["end_energy"] for r in rows),
        "fast": sum(r["fast"] for r in rows),
        "misread": sum(len(r["misread"]) for r in rows),
        "names": sum(r["names"] for r in rows),
        "sim": round(float(np.mean(sims)), 4) if sims else None,
        "synth_p50_ms": round(float(np.percentile(times, 50))) if times else None,
        "synth_p90_ms": round(float(np.percentile(times, 90))) if times else None,
        "rtf": round(float(np.mean(rtf)), 3) if rtf else None,
    }


def bootstrap(
    a: list[dict], b: list[dict], *, resamples: int = RESAMPLES, seed: int = SEED
) -> dict | None:
    """같은 문장 쌍으로 CER(a) - CER(b) 의 95% 구간(편집 거리 합 / 글자 수 합)."""
    pairs = {r["item"]: r for r in b}
    matched = [(r, pairs[r["item"]]) for r in a if r["item"] in pairs]
    if not matched:
        return None
    ea = np.array([x["edits"] for x, _ in matched], dtype=float)
    eb = np.array([y["edits"] for _, y in matched], dtype=float)
    chars = np.array([x["chars"] for x, _ in matched], dtype=float)
    index = np.random.default_rng(seed).integers(0, len(matched), size=(resamples, len(matched)))
    picked = chars[index].sum(axis=1)
    diff = (ea[index].sum(axis=1) - eb[index].sum(axis=1)) / np.maximum(picked, 1)
    return {
        "n": len(matched),
        "diff": round(float((ea.sum() - eb.sum()) / chars.sum()), 4),
        "low": round(float(np.percentile(diff, 2.5)), 4),
        "high": round(float(np.percentile(diff, 97.5)), 4),
    }


def summarize(rows: list[dict]) -> dict:
    groups: dict[tuple[str, str, int], list[dict]] = defaultdict(list)
    for row in rows:
        groups[(row["label"], row["group"], row["seed"])].append(row)
    labels = sorted({r["label"] for r in rows})
    names = ["kss", "dev.server", "dev.korean", "qa"]
    main = {
        label: {g: aggregate(groups[(label, g, 1)]) for g in names if groups.get((label, g, 1))}
        for label in labels
    }
    compare: dict[str, dict] = {}
    for label in labels:
        if label in (ORIGINAL, BASELINE):
            continue
        entry = {}
        if groups.get((ORIGINAL, "kss", 1)) and groups.get((label, "kss", 1)):
            entry["kss_vs_original"] = bootstrap(
                groups[(label, "kss", 1)], groups[(ORIGINAL, "kss", 1)]
            )
        for g in names:
            if groups.get((BASELINE, g, 1)) and groups.get((label, g, 1)):
                entry[f"{g}_vs_{BASELINE}"] = bootstrap(
                    groups[(label, g, 1)], groups[(BASELINE, g, 1)]
                )
        compare[label] = entry
    if groups.get((ORIGINAL, "kss", 1)) and groups.get((BASELINE, "kss", 1)):
        compare[BASELINE] = {
            "kss_vs_original": bootstrap(groups[(BASELINE, "kss", 1)], groups[(ORIGINAL, "kss", 1)])
        }
    spread: dict[str, dict] = {}
    for label in labels:
        for g in ("dev.server", "dev.korean"):
            by_item: dict[str, list[dict]] = defaultdict(list)
            for (lab, grp, _seed), members in groups.items():
                if lab == label and grp == g:
                    for r in members:
                        by_item[r["item"]].append(r)
            if not by_item or max(len(v) for v in by_item.values()) < 2:
                continue
            spread.setdefault(label, {})[g] = {
                "items": len(by_item),
                "runs": max(len(v) for v in by_item.values()),
                "mean_max_cer": round(
                    float(np.mean([max(r["cer"] for r in v) for v in by_item.values()])), 4
                ),
                "any_truncation": sum(any(r["truncation"] for r in v) for v in by_item.values()),
            }
    return {"main": main, "compare": compare, "spread": spread}


def fmt(value, digits: int = 3) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def render(summary: dict) -> str:
    lines = [
        "# 겨루기 채점 결과",
        "",
        "규칙: SCORING.md. CER 은 편집 거리 합 / 글자 수 합. 시드 1 판.",
        "",
    ]
    titles = {
        "kss": "KSS 평가용",
        "dev.server": "도메인 개발용(서버 음성용 글)",
        "dev.korean": "도메인 개발용(전부 한글 글)",
        "qa": "잘림 시험(봉인 제외)",
    }
    for g, title in titles.items():
        rows = [(label, data[g]) for label, data in summary["main"].items() if g in data]
        if not rows:
            continue
        lines += [
            f"## {title}",
            "",
            "| 판 | 문장 | CER | 잘림 후보(끝말/에너지) | 빠름 | 오독 후보 | 화자 유사도 | 합성 p50/p90 ms | RTF |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for label, a in rows:
            lines.append(
                f"| {label} | {a['n']} | {fmt(a['cer'])} | {a['truncation']} ({a['tail_missing']}/{a['end_energy']}) | {a['fast']} "
                f"| {a['misread']}/{a['names']} | {fmt(a['sim'])} | {fmt(a['synth_p50_ms'])}/{fmt(a['synth_p90_ms'])} | {fmt(a['rtf'])} |"
            )
        lines.append("")
    lines += [
        "## 차이와 95% 구간(쌍 부트스트랩)",
        "",
        "| 판 | 비교 | 문장 | CER 차이 | 95% 구간 |",
        "|---|---|---|---|---|",
    ]
    for label, entry in summary["compare"].items():
        for name, b in entry.items():
            if b:
                lines.append(
                    f"| {label} | {name} | {b['n']} | {fmt(b['diff'], 4)} | {fmt(b['low'], 4)} ~ {fmt(b['high'], 4)} |"
                )
    lines += [
        "",
        "## 흔들림(도메인 개발용, 시드별 반복)",
        "",
        "| 판 | 꼴 | 문장 | 반복 | 문장별 최대 CER 평균 | 한 번이라도 잘림 후보 |",
        "|---|---|---|---|---|---|",
    ]
    for label, entry in summary["spread"].items():
        for g, s in entry.items():
            lines.append(
                f"| {label} | {g} | {s['items']} | {s['runs']} | {fmt(s['mean_max_cer'])} | {s['any_truncation']} |"
            )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--asr", type=Path, required=True, help="transcribe.py 가 쓴 폴더(<판>/asr.jsonl)"
    )
    parser.add_argument("--kss-meta", type=Path, required=True)
    parser.add_argument("--splits", type=Path, default=ROOT / "voice-tts/data/kss_splits.json")
    parser.add_argument("--dev", type=Path, default=ROOT / "voice-tts/eval/sets/domain_dev.jsonl")
    parser.add_argument("--qa", type=Path, help="qa_sentences.jsonl(원문이 든 노트북 쪽 파일)")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    refs = load_refs(args.kss_meta, args.splits, args.dev, args.qa)
    records = [r for path in sorted(args.asr.glob("*/asr.jsonl")) for r in read_jsonl(path)]
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out) as work:
        rows = score_records(records, refs, node_converter(Path(work)))
    summary = summarize(rows)
    (args.out / "summary.json").write_bytes(
        json.dumps(summary, ensure_ascii=False, indent=1).encode("utf-8")
    )
    (args.out / "summary.md").write_bytes(render(summary).encode("utf-8"))
    (args.out / "items.jsonl").write_bytes(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode("utf-8")
    )
    print(render(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
