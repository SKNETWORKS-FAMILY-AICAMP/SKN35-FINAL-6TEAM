"""로컬에 남은 학습 및 평가 자료를 읽는다. 과거 상담 내용은 디스크에 다시 쓰지 않는다."""

import json
import re
import runpy
import unicodedata
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

import retest_cases as old
import run

ROOT = Path(__file__).resolve().parents[3]
PC = ROOT / "var/buildwise-pc"
ML = ROOT / "scripts/rag_ml"
OUT = ROOT / "var/buildwise-consult-eval"


def lines(path):
    with path.open(encoding="utf8") as fp:
        for line in fp:
            if line.strip():
                yield json.loads(line)


def normalized(s):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", s).casefold())


def masked(s):
    return re.sub(r"\d+", "#", normalized(s))


def intents():
    with TemporaryDirectory(dir=PC) as temp, redirect_stdout(None):
        dirs = [Path(temp) / f"intent-v{i}" for i in range(1, 6)]
        dirs[0].symlink_to(run.DATA, target_is_directory=True)
        old.prepare_v2.build(dirs[0], dirs[1])
        old.prepare_v3.build(dirs[1], dirs[0], dirs[2])
        old.prepare_v4.build(dirs[2], dirs[3])
        old.prepare_v5.build(dirs[3], dirs[4])
        for folder, size in zip(dirs, old.TRAIN, strict=True):
            splits = run.check(folder)
            if len(splits["train"]) != size:
                raise ValueError(folder.name)
            for split, rows in splits.items():
                for row in rows:
                    yield folder.name + "/" + split, row["turns"][::2]


def interior():
    folder = ML / "interior_sft"
    source = runpy.run_path(str(folder / "prepare.py"))
    total = 0
    for s in (102, 544):
        inv = json.loads(
            (source["DATA"] / f"aihub_{s}_full_inventory.json").read_bytes()
        )
        refs = (
            source["rows"]("aihub_102_furniture_refs.jsonl")
            if s == 102
            else [
                r for r in source["rows"]("qa.jsonl") if r["source_id"] == "aihub-544"
            ]
        )
        for r in source[f"recover_{s}"](refs, inv):
            total += 1
            yield (
                f"interior/{s}",
                [m["content"] for m in r["history"] if m["role"] == "user"]
                + [r["question"]],
            )
    if total != 8562:
        raise ValueError("가구 원문 참조 개수")
    for r in runpy.run_path(str(folder / "followup_examples.py"))["synthetic_rows"]():
        yield "interior/synthetic", [r["question"]]
    for file in folder.glob("*.json"):
        data = json.loads(file.read_bytes())
        for q in data.get("questions", []):
            yield "interior/heldout", [q]
        for case in data.get("cases", []):
            if "inputs" in case:
                yield (
                    "interior/heldout",
                    [
                        m["content"]
                        for m in case["inputs"]["history"]
                        if m["role"] == "user"
                    ]
                    + [case["inputs"]["question"]],
                )
            if "turns" in case:
                yield "interior/heldout", [t["question"] for t in case["turns"]]


def history():
    yield from intents()
    for p in (ML / "pc_intent/blind.jsonl", PC / "intent-rag-retest/questions.jsonl"):
        for r in lines(p):
            yield "intent/heldout", r["turns"][::2]
    for ver in range(6, 13):
        folder = (
            ML / "pc_sft"
            if ver == 6
            else ML / "pc_sft/v7"
            if ver == 7
            else PC / f"reply-v{ver}-data"
        )
        for split in ["train" if ver < 11 else "focus", "dev", "test"]:
            for r in lines(folder / (split + ".jsonl")):
                yield (
                    f"reply-v{ver}/{split}",
                    r.get("history", [])[::2] + [r["question"]],
                )
    for r in lines(PC / "reply-v12-retest/exam.jsonl"):
        yield "reply/heldout", r["history"][::2] + [r["question"]]
    for p in (ROOT / "docs/김경민/파인튜닝데이터").glob("*.jsonl"):
        for r in lines(p):
            yield "previous/reports", [r["question"]]
    yield from interior()
    for p in sorted((ROOT / "data/rag").rglob("*.jsonl")):
        for r in lines(p):
            if r.get("question"):
                yield "rag/" + p.name, [r["question"]]
                for t in r.get("turns") or []:
                    if isinstance(t, str):
                        yield "rag/turn", [t]
                    elif isinstance(t, dict) and t.get("role") == "user":
                        yield "rag/turn", [t["content"]]
            if "variants" in r and "scenario" in r:
                for v in r["variants"]:
                    yield "rag/condition", [r["scenario"], v["detail"]]
    for q in json.loads((PC / "intent-rag-retest/rag.json").read_bytes())["questions"]:
        yield "rag/heldout", [q["question"]]


def grams(s):
    return frozenset(s[i : i + 5] for i in range(len(s) - 4))


class Index:
    """숫자를 가린 5글자 집합의 Jaccard 유사도 기준. 희귀 부분 집합으로 후보만 좁힌다."""

    def __init__(self):
        self.prior = set()
        self.new = set()
        self.counts = Counter()
        self.postings = defaultdict(list)
        self.docs = []
        self.rejected = Counter()

    def index(self, s):
        g = grams(s)
        if g:
            i = len(self.docs)
            for term in g:
                self.postings[term].append(i)
            self.docs.append(g)

    def load(self, records):
        for name, customer in records:
            utterances = [masked(x) for x in customer if x]
            if utterances:
                self.counts[name] += 1
                self.prior.update(utterances)
                self.prior.add("".join(utterances))
        for s in self.prior:
            self.index(s)
        self.cut = len(self.docs)
        return self

    def near(self, s):
        g = grams(s)
        n = len(g)
        if not n:
            return None
        # 교집합 크기가 0.75*n 이상이면 가장 드문 n-floor(0.75*n)+1개 중 적어도 하나를 공유한다.
        rare = sorted(g, key=lambda k: len(self.postings.get(k, ())))[
            : n - (3 * n + 3) // 4 + 1
        ]
        seen = set()
        for k in rare:
            for i in self.postings.get(k, ()):
                if i in seen:
                    continue
                seen.add(i)
                b = self.docs[i]
                m = len(b)
                if 4 * m >= 3 * n and 4 * n >= 3 * m and 7 * len(g & b) >= 3 * (n + m):
                    return "prior_near" if i < self.cut else "new_near"
        return None

    def accept(self, turns):
        users = [masked(q) for q in turns[::2]]
        q = users[-1]
        whole = "".join(users)
        if self.prior.intersection(users + [whole]):
            reason = "prior_equal"
        elif q in self.new:
            reason = "new_equal"
        else:
            reason = self.near(q)
        if reason:
            self.rejected[reason] += 1
            return False
        self.new.add(q)
        self.index(q)
        return True


if __name__ == "__main__":
    i = Index().load(history())
    print(len(i.prior), i.counts)
