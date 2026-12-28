"""고정된 가상 시험과 비공개 채점표 분리. 외부 연결이나 모델 호출 없음."""

import hashlib
import json
import random
import re
import tempfile
import unicodedata
from collections import Counter
from functools import lru_cache
from pathlib import Path
from uuid import uuid5

import rag_retest
from app.rag.points import POINT_NAMESPACE, Point
from app.rag.search import search
from cases import DOMAINS, TYPES, build
from overlap import OUT, Index, history, lines, masked
from run import digest, dumps

PLAN = """한국어 상담의 현재 조건을 JSON 객체 하나로만 반환. intent는 spec(자료·사양), price(가격·잔액 계산), recommend(후보 선택), compatibility(단일 한도 판정), change(조건 정정이나 가구 교체), upgrade(PC 부품 교체), recall(기존 조건 다시 확인), what_if(가정 계산) 중 하나. 확정이나 가정 변경은 계산보다 우선. 변경 없는 원래 예산 계산은 price. 자료와 배송을 같이 묻는 경우 spec. budget_krw는 해당 상품군의 확정 예산, trial_budget_krw는 마지막 요청의 가정 예산. 둘 다 원 정수, 없으면 생략. keep은 계속 쓸 물건 이름만 문자열 배열. items는 검색할 제품명·기술·주제어 문자열 배열. 가격·재고는 검색하지 않음."""
ANSWER = """한국어 판매 상담원으로 마지막 요청에만 짧고 자연스럽게 답하세요. 이전 대화의 취소와 가정을 구분하세요. 시험용 가상 상품과 제공 자료만 근거로 삼으세요. 금액은 물어본 결과만 원으로 적고 잔액·초과·딱 맞음을 구분하세요. 선택은 이름 하나 또는 후보 없음, 한도 판정은 충족 여부를 명시하세요. 확인되지 않은 사실은 확정하지 마세요."""
FILES = ("questions.jsonl", "gold.jsonl")
MANIFEST = "manifest.json"


@lru_cache
def pool():
    from app.domains.interior.consultation import retrieval as room

    return {
        "pc": [
            Point(uuid5(POINT_NAMESPACE, d["chunk_key"]), d, None)
            for d in rag_retest.corpus()
        ],
        "interior": room._load_points(
            room.DEFAULT_CARDS, room.DEFAULT_SUPPLEMENT, room.DEFAULT_EXPANDED
        ),
    }


def pool_hash():
    return {
        d: hashlib.sha256(
            json.dumps(
                [p.payload for p in v], sort_keys=True, ensure_ascii=False
            ).encode()
        ).hexdigest()
        for d, v in pool().items()
    }


@lru_cache(maxsize=15000)
def retrieve(domain, query):
    if not query.strip():
        return ()
    return tuple(
        hit.point.payload["chunk_key"] for hit in search(pool()[domain], query, limit=3)
    )


def messages(question, stage):
    if stage not in ("plan", "answer"):
        raise ValueError("평가 단계")
    text = PLAN if stage == "plan" else ANSWER + "\n" + question["facts"]
    return [{"role": "system", "content": text}] + [
        {"role": "user" if i % 2 == 0 else "assistant", "content": t}
        for i, t in enumerate(question["turns"])
    ]


def norm(text):
    return re.sub(r"[\s,\-·_]+", "", unicodedata.normalize("NFKC", text).casefold())


def matches(text, pattern):
    return all(
        re.search(p.replace(" ", ""), norm(text), re.IGNORECASE)
        for p in pattern.split("&")
    )


def validate(q, g, docs):
    if (
        q["domain"] not in DOMAINS
        or q["id"] != g["id"]
        or not q["synthetic"]
        or len(q["turns"]) % 2 != 1
        or not all(s.strip() for s in q["turns"])
        or (g["category"] == "memory" and len(q["turns"]) < 3)
        or set(q) != {"id", "domain", "turns", "facts", "synthetic"}
    ):
        raise ValueError("입력 구조")
    if not (g["terms"] or g["outcome"] or g["formula"]):
        raise ValueError("채점 기준 부재")
    if g["evidence"]:
        text = docs[q["domain"]][g["evidence"]]
        if text not in q["facts"] or not matches(text, g["terms"][0]):
            raise ValueError(("근거와 필수 단서 불일치", g["evidence"]))
    if g["formula"]:
        op, *xs = g["formula"]
        if op == "balance":
            valid = g["amount"] + sum(xs[1:]) == xs[0] and xs[0] == (
                g["plan"]["trial_budget_krw"] or g["plan"]["budget_krw"]
            )
        else:
            valid = op == "total" and g["amount"] == sum(xs) and g["amount"] > 0
        if not valid:
            raise ValueError(("계산 역검산", g["family"]))
    if g["tags"]:
        if any(x not in q["facts"] for x in g["tags"][1:]):
            raise ValueError("후보 누락")
        if g["outcome"] != "none" and set(g["terms"] + g["reject"]) != set(
            g["tags"][1:]
        ):
            raise ValueError("선택지 충돌")


def documents():
    return {
        d: {p.payload["chunk_key"]: p.payload["chunk_text"] for p in v}
        for d, v in pool().items()
    }


def checked(folder=OUT):
    info = json.loads((folder / MANIFEST).read_bytes())
    if (
        info["hashes"] != {k: digest(folder / k) for k in FILES}
        or info["corpus"] != pool_hash()
        or info["prompt"] != prompt_hash()
    ):
        raise ValueError("입력, 정답, 프롬프트 또는 검색 후보 변경")
    seen = set()
    docs = documents()
    for q, g in zip(*(lines(folder / k) for k in FILES), strict=True):
        validate(q, g, docs)
        if q["id"] in seen:
            raise ValueError("식별자 중복")
        seen.add(q["id"])
        yield q, g
    if len(seen) != info["n"]:
        raise ValueError("총수 불일치")


def prompt_hash():
    return hashlib.sha256(dumps([PLAN, ANSWER]).encode()).hexdigest()


def freeze(ix, folder):
    docs = documents()
    rows = []
    counts = Counter()
    print("고정 문항 생성", flush=True)
    final = set()
    families = Counter()
    for i, (q, g) in enumerate(build(ix)):
        ref = g["evidence"]
        domain = q["domain"]
        if ref:
            q["facts"] = (docs[domain][ref] + "\n" + q["facts"]).strip()
        q["id"] = g["id"] = "bw" + hashlib.sha256(dumps(q).encode()).hexdigest()[:16]
        validate(q, g, docs)
        k = masked(q["turns"][-1])
        if k in final or any(masked(t) in ix.prior for t in q["turns"][::2]):
            raise ValueError("중복")
        final.add(k)
        counts[domain + "/" + g["category"]] += 1
        families[domain + "/" + g["category"] + "/" + g["family"]] += 1
        rows.append((q, g))
        if (i + 1) % 6000 == 0:
            print(i + 1, flush=True)
    if counts != {
        d + "/" + c: (1000 if i < 4 else 10000)
        for d in DOMAINS
        for i, c in enumerate(TYPES)
    }:
        raise ValueError("할당량")
    random.Random(714).shuffle(rows)
    for i, file in enumerate(FILES):
        with (folder / file).open("x", encoding="utf8") as f:
            for pair in rows:
                print(dumps(pair[i]), file=f)
    info = {
        "n": len(rows),
        "core": sum(g["core"] for q, g in rows),
        "counts": counts,
        "families": families,
        "masked_unique": len(final),
        "prior_count": len(ix.prior),
        "history_rows": ix.counts,
        "rejections": ix.rejected,
        "reference_cases": sum(bool(g["evidence"]) for q, g in rows),
        "documents": {d: len(v) for d, v in docs.items()},
        "corpus": pool_hash(),
        "prompt": prompt_hash(),
        "hashes": {k: digest(folder / k) for k in FILES},
    }
    (folder / MANIFEST).write_text(
        json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    print("재검증", sum(1 for _ in checked(folder)), counts, ix.rejected)


if __name__ == "__main__":
    if OUT.exists():
        raise FileExistsError("기존 시험은 보존합니다. 새 경로를 선택하세요.")
    with tempfile.TemporaryDirectory(dir=OUT.parent) as tmp:
        freeze(Index().load(history()), Path(tmp))
        Path(tmp).rename(OUT)
