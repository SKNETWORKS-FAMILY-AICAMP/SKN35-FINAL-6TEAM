"""Prepare private Korean PC intent data. Only summary counts go to stdout."""

import csv
import hashlib
import io
import json
import os
import random
import re
import tarfile
import unicodedata
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from run import DATA, PROMPTS, SPLITS, check, digest, dumps

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "var/buildwise-interior/supervised_qa"
ARCHIVE = SOURCE / "source_files/aihub_102_all.tar"
HERE = Path(__file__).resolve().parent
# Each original label must also have explicit support in the customer's wording.
RULES = {
    "recommend": (
        "제품_추천_요청 제품_추천_질문",
        r"추천|권해|골라|적당|좋을까|괜찮은|어떤게좋|뭐가좋",
        370,
    ),
    "compare": ("제품_정보_비교", r"비교|차이|다른|달라|틀려|보다|둘중|중에|뭐가더", 180),
    "price": ("제품_가격_질문", r"얼마|가격|비용|원대|금액|최저가|비싸|저렴", 200),
    "compatibility": (
        "제품_호환_질문 제품_호환_확인",
        r"호환|장착|연결|같이쓰|같이사용|맞나요|인식되",
        180,
    ),
    "spec": (
        "제품_정보_질문 제품_구성_질문",
        r"용량|메모리|무게|해상도|포트|몇기가|몇인치|사양|탑재|포함|몇헤르츠|몇코어|램이|주사율",
        240,
    ),
    "stock": ("제품_재고_질문 제품_입고_질문", r"재고|입고|품절|남아|남았|들어오", 130),
    "support": (
        "AS_방법_질문 AS_방법_요청 AS_비용_질문 제품_불량_질문",
        r"수리|고장|불량|에이에스|as|a/s|안켜|먹통|꺼져|깨져",
        150,
    ),
}
LABELS = {
    tag: (key, re.compile(pattern))
    for key, (tags, pattern, _) in RULES.items()
    for tag in tags.split()
}
DESKTOP = re.compile(
    "조립|데스크[탑톱]|컴퓨터본체|게이밍pc|그래픽카드|메인보드|라이젠|지포스|라데온|cpu|rtx|gtx|쿨러|ssd"
)
DEVICE = re.compile(
    "컴퓨터|노트북|맥북|조립pc|게이밍pc|모니터|마우스|키보드|데스크[탑톱]|그래픽카드|메인보드|라이젠|지포스|라데온|cpu|rtx|gtx|ssd|램카드|쿨러|아이맥"
)
UNSAFE = re.compile(
    r"[#@<>]|https?://|www\.|(?:\d[\s().-]*){8}|0[1-6]\d?[- )]\s*\d|주소|연락처|전화번호|주민번호|계좌|비밀번호|아이디|성함|카톡|주문번호|송장|[가-힣]{2,4}(?:님|고객님)|[가-힣]+(?:시|구)\s+[가-힣]+(?:구|동|로)\b",
    re.IGNORECASE,
)


def clean(q):
    return re.sub(r"[^a-z0-9가-힣]", "", unicodedata.normalize("NFKC", q).casefold())


def key(text):
    return hashlib.sha256(text.encode()).hexdigest()[:20]


def source_rows():
    info = json.loads((SOURCE / "aihub_102_full_inventory.json").read_text("utf8"))
    if digest(ARCHIVE) != info["archive_sha256"]:
        raise ValueError("AI Hub 102 archive hash mismatch")
    with tarfile.open(ARCHIVE) as archive:
        for member in archive:
            split = "Validation" if "/2.Validation/" in member.name else "Training"
            blob = archive.extractfile(member).read()
            if hashlib.sha256(blob).hexdigest() != info["files"][split]["sha256"]:
                raise ValueError("AI Hub split hash mismatch")
            with zipfile.ZipFile(io.BytesIO(blob)) as z:
                files = [n for n in z.namelist() if n.endswith(".csv")]
                if len(files) != info["files"][split]["csv_files"]:
                    raise ValueError("missing CSV")
                # Furniture/accessories can mention PC terms but have a different purchase target.
                electronics = [n for n in files if Path(n).name.startswith("디지털가전_")]
                if len(electronics) != 1:
                    raise ValueError("디지털가전 CSV를 확인하세요. Python 3.12 이상을 사용하세요.")
                for name in electronics:
                    with z.open(name) as f:
                        for r in csv.DictReader(
                            io.TextIOWrapper(f, encoding="utf-8-sig", newline="")
                        ):
                            if (
                                r["발화자"].strip() == "c"
                                and r["QA여부"].strip() == "q"
                                and r["인텐트"].strip() in LABELS
                            ):
                                yield split, name, r


def real_rows():
    buckets = defaultdict(list)
    labels = defaultdict(set)
    for split, name, r in source_rows():
        text = r["발화문"].strip()
        if (
            not 9 <= len(text) <= 180
            or r["사람"].strip()
            or r["장소"].strip()
            or UNSAFE.search(text)
        ):
            continue
        normalized = clean(text)
        tag = r["인텐트"].strip()
        intent, pattern = LABELS[tag]
        if not DEVICE.search(normalized) or not pattern.search(normalized):
            continue
        if re.search(
            "태블릿pc|pc방|핸드폰|휴대폰|스마트폰|휴대전화|자동차|차량용|티브이|냉장고|세탁기|책상|의자|파우치|노트북가방",
            normalized,
        ):
            continue
        group = key("102/" + r["상담번호"].strip())
        if not r["상담번호"].strip():
            continue
        labels[normalized].add(intent)
        entry = {
            "source": "aihub102",
            "group": group,
            "task": "route",
            "turns": [text],
            "target": {"intent": intent},
            "original_label": tag,
            "locator": [split, Path(name).name, int(r["IDX"])],
        }
        buckets[split, intent].append(entry)

    # Validation wins. One question per conversation; remove numeric variants and
    # near copies by character trigram Dice, including within each split.
    seen_groups = set()
    shapes = set()
    index = defaultdict(list)
    lengths = []
    for split in ("Validation", "Training"):
        for intent, (_, _, cap) in RULES.items():
            items = buckets[split, intent]
            items.sort(
                key=lambda e: (not bool(DESKTOP.search(clean(e["turns"][0]))), key(e["turns"][0]))
            )
            selected = 0
            for e in items:
                q = clean(e["turns"][0])
                shape = re.sub(r"\d+", "0", q)
                if e["group"] in seen_groups or len(labels[q]) > 1 or shape in shapes:
                    continue
                grams = {shape[i : i + 3] for i in range(len(shape) - 2)}
                counts = Counter(j for g in grams for j in index[g])
                if any(2 * n >= 0.82 * (len(grams) + lengths[j]) for j, n in counts.items()):
                    continue
                for g in grams:
                    index[g].append(len(lengths))
                lengths.append(len(grams))
                shapes.add(shape)
                seen_groups.add(e["group"])
                dest = (
                    "train"
                    if split == "Training"
                    else ("validation" if selected % 2 == 0 else "test")
                )
                yield dest, e
                selected += 1
                if selected >= (cap if split == "Training" else 40):
                    break


def build():
    from heldout import heldout
    from scenarios import plans

    if DATA.exists() or DATA.with_suffix(".zip").exists():
        raise FileExistsError("기존 데이터 보존을 위해 새 빈 경로에서 실행하세요.")
    result = {s: [] for s in SPLITS}
    for split, e in real_rows():
        result[split].append(e)
    for split, e in [*plans(), *heldout()]:
        result[split].append(e)
    DATA.mkdir(parents=True, exist_ok=False)
    manifest = {
        "version": 1,
        "prompts": PROMPTS,
        "source_url": "https://www.aihub.or.kr/aihubdata/data/view.do?dataSetSn=102",
        "source": "한국지능정보사회진흥원 AI Hub 소상공인 고객 주문 질의-응답 텍스트",
        "archive_sha256": digest(ARCHIVE),
        "files": {},
        "counts": {},
    }
    for split, records in result.items():
        file = DATA / f"{split}.jsonl"
        random.Random("pc-v1/" + split).shuffle(records)
        with file.open("w", encoding="utf8", newline="\n") as f:
            for row in records:
                print(dumps(row), file=f)
        manifest["counts"][split] = dict(
            Counter(e["source"] + "/" + e["target"]["intent"] for e in records)
        )
        manifest["files"][file.name] = digest(file)
    (DATA / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", "utf8"
    )
    check(DATA)


def bundle():
    check(DATA)
    # Keep the existing desktop checkout untouched when extracting from repo root.
    common = HERE.parent / "interior_sft"
    with zipfile.ZipFile(DATA.with_suffix(".zip"), "x", zipfile.ZIP_DEFLATED) as z:
        for p in [
            *(DATA / f"{s}.jsonl" for s in SPLITS),
            DATA / "manifest.json",
            HERE / "run.py",
            HERE / "README.md",
            common / "train.py",
            common / "runtime.py",
        ]:
            z.write(p, (DATA.relative_to(ROOT) / p.name).as_posix())


if __name__ == "__main__":
    import argparse

    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--bundle", action="store_true", help="검사한 데이터와 실행 코드만 로컬 ZIP으로 묶기"
    )
    if parser.parse_args().bundle:
        bundle()
    else:
        build()
