"""Build hardware retrieval triplets from reviewed facts and isolate held-out passages."""

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

from app.core.config import REPO_ROOT
from app.domains.hardware.pc_consultation.reviewed_documents import manufacturer_points
from app.domains.hardware.rag_sources import (
    load_fit_spec_points,
    load_gpu_power_points,
    load_power_spec_points,
    load_staging_points,
)
from app.rag.dataset_builder import (
    TripletExample,
    exclude_reserved_passages,
    mine_hard_negative,
    passage_source_urls,
    reserved_passage_keys,
    split_triplets_by_group,
    text_fingerprint,
    verify_zero_leakage,
    write_triplet_dataset,
)
from app.rag.domain_finetune import read_domain_rows
from app.rag.evaluate import QUESTIONS
from app.rag.hard_negative_experiment import PROBES
from app.rag.loader import load_corpus
from app.rag.points import Point, build_points
from app.rag.reranker import LexicalProximityReranker
from app.rag.training import read_questions

DEFAULT_OUTPUT_DIR = REPO_ROOT / "data" / "rag" / "training" / "hardware_finetune_v2"
SEED = 20261202

_FIT_FIELDS = {
    "gpu": (
        ("장착 길이", "그래픽카드 장착 길이"),
        ("권장 파워", "권장 파워 정격 용량"),
        ("PCIe 8핀", "필요한 PCIe 8핀 전원 단자 수"),
        ("12VHPWR", "필요한 12VHPWR 단자 수"),
    ),
    "case": (
        ("지원 메인보드", "지원 메인보드 규격"),
        ("최대 GPU 길이", "GPU 장착 길이 한도"),
        ("최대 쿨러 높이", "CPU 쿨러 높이 한도"),
        ("최대 파워 길이", "파워 장착 길이 한도"),
        ("지원 파워", "지원 파워 폼팩터"),
    ),
    "cpu": (
        ("소켓 ", "CPU 소켓 규격"),
        ("스레드", "CPU 스레드 수"),
        ("지원 메모리", "지원 메모리 종류"),
        ("최대 메모리", "최대 메모리 용량"),
    ),
    "cooler": (
        ("높이 ", "CPU 쿨러 높이"),
        ("지원 소켓", "지원 CPU 소켓"),
        ("라디에이터", "라디에이터 규격"),
        ("tubing_length_mm", "수랭 튜브 길이"),
    ),
    "psu": (
        ("길이 ", "파워 본체 길이"),
        ("PCIe 8핀", "제공되는 PCIe 8핀 단자 수"),
        ("규격 ", "파워 폼팩터"),
        ("정격 출력", "파워 정격 출력"),
        ("sata_power_connectors", "SATA 전원 단자 수"),
    ),
    "motherboard": (
        ("M.2 슬롯", "M.2 슬롯 구성"),
        ("SATA ", "SATA 포트 개수"),
        ("PCIe x16", "PCIe x16 슬롯 지원 여부"),
        ("폼팩터 ", "메인보드 폼팩터"),
        ("ram_form_factor", "메모리 슬롯 폼팩터"),
        ("chipset ", "메인보드 칩셋"),
    ),
    "ram": (
        ("높이 ", "메모리 모듈 높이"),
        ("spd_speed_mtps", "메모리 기본 SPD 속도"),
        ("spd_voltage_v", "메모리 기본 SPD 전압"),
        ("tested_voltage_v", "제조사 시험 전압"),
        ("pin_count", "메모리 모듈 핀 수"),
        ("ram_form_factor", "메모리 모듈 폼팩터"),
        ("총 ", "메모리 총 용량"),
    ),
    "storage": (("인터페이스 ", "저장장치 연결 프로토콜"),),
}

_FIT_QUESTIONS = (
    "{name}의 {field} 정보를 확인해 주세요.",
    "{name} 사양을 비교 중인데 {field} 정보가 궁금해요.",
)

_POWER_QUESTIONS = (
    "{name}의 공식 {field} 수치를 알려주세요.",
    "전원 예산을 계산하려고 해요. {name}의 {field} 정보를 알려주세요.",
)


def _display_name(point: Point) -> str:
    target = str(point.payload.get("target") or "").strip()
    title = str(point.payload.get("source_title") or "").strip()
    for suffix in (" 제조사 공식 규격", " 공식 소비전력 자료", " 공식 전력 사양"):
        if title.endswith(suffix):
            raw = title[: -len(suffix)].strip()
            if target and target.casefold() not in raw.casefold():
                return f"{raw} ({target})"
            return raw
    return target or title


def _fit_question(point: Point, index: int) -> str | None:
    component = point.payload["metadata"]["component"]
    body = point.payload["chunk_text"].partition("): ")[2]
    fields = [label for marker, label in _FIT_FIELDS[component] if marker in body]
    if fields:
        return _FIT_QUESTIONS[index % 2].format(
            name=_display_name(point), field=fields[index % len(fields)]
        )
    return None


def _power_question(point: Point, name: str, index: int) -> str | None:
    found = re.search(r"\): (최대 전력 한도|소비전력) ", point.payload["chunk_text"])
    if found:
        return _POWER_QUESTIONS[index % 2].format(name=name, field=found[1])
    return None


def _power_is_in_fit(fit: Point, power: Point) -> bool:
    body = fit.payload["chunk_text"].partition("): ")[2]
    if "최대 전력 한도 " in power.payload["chunk_text"]:
        return "최대 전력 " in body
    return bool(re.search(r"\b\w+_w\b|전력 ", body))


def _model_group(point: Point) -> str:
    return text_fingerprint(_display_name(point))


def _different_model(point: Point, pool: list[Point]) -> list[Point]:
    model = _model_group(point)
    target = text_fingerprint(point.payload["target"])
    key = point.payload["chunk_key"]
    return [
        candidate
        for candidate in pool
        if candidate.payload["chunk_key"] == key
        or (
            _model_group(candidate) != model
            and text_fingerprint(candidate.payload["target"]) != target
        )
    ]


def _group_shared_sources(
    examples: list[TripletExample], points: dict[str, Point]
) -> list[TripletExample]:
    groups = {row.source_group: row.source_group for row in examples}

    def root(group: str) -> str:
        while groups[group] != group:
            groups[group] = groups[groups[group]]
            group = groups[group]
        return group

    owners: dict[tuple[str, str], str] = {}
    for example in examples:
        group = example.source_group
        for key in example.gold:
            payload = points[key].payload
            refs = [
                ("source", payload["source_key"]),
                ("text", text_fingerprint(payload["chunk_text"])),
                *(("url", url) for url in sorted(passage_source_urls(payload))),
            ]
            for ref in refs:
                owner = owners.setdefault(ref, group)
                left, right = sorted((root(owner), root(group)))
                groups[right] = left
    return [row.model_copy(update={"source_group": root(row.source_group)}) for row in examples]


def _mined_reason(style: str, negative: Point) -> str:
    payload = negative.payload
    if style.startswith("staging_"):
        return f"유사 검증 문단({payload['target']} · {payload['topics'][0]})으로 질문의 세부 조건과 다르다."
    if style.startswith("sibling_"):
        return f"같은 부품 분류의 다른 모델({_display_name(negative)})에 대한 규격이다."
    return f"다른 그래픽카드 칩셋({payload['target']})의 공식 전력 사양이다."


def _isolate_validation_gold(
    train_rows: list[TripletExample],
    validation_gold: set[str],
    eligible: dict[str, Point],
    automatic_pools: dict[str, list[Point]],
    reranker: LexicalProximityReranker,
) -> tuple[list[TripletExample], int]:
    for_training = exclude_reserved_passages(eligible.values(), [{"gold": sorted(validation_gold)}])
    safe_pools = {
        style: [p for p in pool if p.payload["chunk_key"] in for_training]
        for style, pool in automatic_pools.items()
    }
    result = []
    replaced = 0
    for row in train_rows:
        if not set(row.gold) <= for_training.keys():
            raise ValueError(f"{row.id}: 검증 근거와 겹치는 학습 정답 문단입니다.")
        if row.negative in for_training:
            result.append(row)
            continue
        pool = safe_pools.get(row.query_style)
        if not pool:
            continue
        if row.query_style.startswith(("sibling_", "gpu_chipset_")):
            pool = _different_model(eligible[row.gold[0]], pool)
        try:
            negative = mine_hard_negative(row.question, row.gold, pool, reranker=reranker)
        except ValueError:
            continue
        result.append(
            row.model_copy(
                update={
                    "negative": negative.payload["chunk_key"],
                    "negative_reason": _mined_reason(row.query_style, negative),
                }
            )
        )
        replaced += 1
    return result, replaced


def build_hardware_finetune_dataset(
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    *,
    seed: int = SEED,
) -> dict[str, Any]:
    """Generate and validate hardware triplets against the fixed evaluation inputs."""
    rng = np.random.default_rng(seed)
    reranker = LexicalProximityReranker()

    eval_40 = read_questions(QUESTIONS, allow_empty_gold=True)
    eval_20 = read_questions(PROBES)
    heldout_20 = [row for row in eval_20 if row.get("group") == "heldout_passage"]
    reserved_passage_rows = [*eval_40, *heldout_20]
    reserved_questions = [row["question"] for row in [*eval_40, *eval_20]]
    reserved_keys = reserved_passage_keys(reserved_passage_rows)

    base_points = build_points(load_corpus())
    mfg_points = manufacturer_points()
    staging_verified = [
        p for p in load_staging_points() if p.payload["verification_status"] == "verified"
    ]
    fit_points = load_fit_spec_points()
    power_points = load_power_spec_points()
    gpu_power_points = load_gpu_power_points()

    all_points = [
        *base_points,
        *mfg_points,
        *staging_verified,
        *fit_points,
        *power_points,
        *gpu_power_points,
    ]
    eligible = exclude_reserved_passages(all_points, reserved_passage_rows)
    valid_keys = set(eligible)
    evidence_prints = {
        key: text_fingerprint(point.payload["chunk_text"]) for key, point in eligible.items()
    }

    examples: list[TripletExample] = []
    used_q: set[str] = {text_fingerprint(q) for q in reserved_questions}

    def add_example(ex: TripletExample) -> bool:
        fp = text_fingerprint(ex.question)
        if fp in used_q:
            return False
        if not ({*ex.gold, ex.negative} <= valid_keys):
            return False
        if any(evidence_prints[key] == evidence_prints[ex.negative] for key in ex.gold):
            return False
        used_q.add(fp)
        examples.append(ex)
        return True

    # 1) Include the 150 human-reviewed domain training pairs (already leakage-isolated).
    for row in read_domain_rows():
        gold_key = row["gold"][0]
        if gold_key not in eligible:
            continue
        src_group = str(eligible[gold_key].payload["source_key"])
        add_example(
            TripletExample(
                id=f"hwv2-rev-{row['id']}",
                question=row["question"],
                gold=list(row["gold"]),
                negative=row["negative"],
                negative_reason="기존 수동 검수된 도메인 하드 네거티브(동일 주제·타 조건 문단).",
                domain="hardware",
                query_style=f"reviewed_{row.get('type', 'domain')}",
                source_group=f"rev:{src_group}",
                is_synthetic_query=False,
            )
        )

    # 2) Staging verified chunks (authored question in metadata + 1 natural follow-up).
    staging_pool = [
        eligible[p.payload["chunk_key"]]
        for p in staging_verified
        if p.payload["chunk_key"] in eligible
    ]
    for idx, point in enumerate(staging_pool, start=1):
        key = point.payload["chunk_key"]
        meta = point.payload["metadata"]
        authored_q = str(meta.get("question") or "").strip()
        target = point.payload["target"]
        topic = point.payload["topics"][0]
        src_group = f"stg:{point.payload['source_key']}"

        queries = []
        if authored_q:
            queries.append((authored_q, False, "staging_authored"))
        queries.append(
            (
                f"{target} 관련해서 '{topic}' 기준이나 실측 수치를 공식 출처 기준으로 확인해 주세요.",
                True,
                "staging_topic_probe",
            )
        )
        for sub_i, (q_text, is_syn, style) in enumerate(queries, start=1):
            neg = mine_hard_negative(q_text, [key], staging_pool, reranker=reranker)
            add_example(
                TripletExample(
                    id=f"hwv2-stg-{idx:03d}-{sub_i}",
                    question=q_text,
                    gold=[key],
                    negative=neg.payload["chunk_key"],
                    negative_reason=_mined_reason(style, neg),
                    domain="hardware",
                    query_style=style,
                    source_group=src_group,
                    is_synthetic_query=is_syn,
                )
            )

    # 3) Same-product cross-attribute contrast (HWFIT vs HWPWR on identical catalog_source_key!).
    fit_by_cat_src = {
        p.payload["metadata"]["catalog_source_key"]: p
        for p in fit_points
        if p.payload["chunk_key"] in eligible
    }
    pwr_by_cat_src = {
        p.payload["metadata"]["catalog_source_key"]: p
        for p in power_points
        if p.payload["chunk_key"] in eligible
    }
    shared_src_keys = sorted(set(fit_by_cat_src) & set(pwr_by_cat_src))
    sampled_models = set()
    for idx, cat_src in enumerate(rng.permutation(shared_src_keys).tolist(), start=1):
        fit_pt = fit_by_cat_src[cat_src]
        pwr_pt = pwr_by_cat_src[cat_src]
        name = _display_name(fit_pt)
        model = _model_group(fit_pt)
        fit_q = _fit_question(fit_pt, idx)
        pwr_q = _power_question(pwr_pt, name, idx)
        if model in sampled_models or not fit_q or not pwr_q or _power_is_in_fit(fit_pt, pwr_pt):
            continue
        sampled_models.add(model)
        group_id = f"fit:{model}"

        add_example(
            TripletExample(
                id=f"hwv2-cross-fit-{idx:03d}",
                question=fit_q,
                gold=[fit_pt.payload["chunk_key"]],
                negative=pwr_pt.payload["chunk_key"],
                negative_reason="같은 모델의 소비전력 또는 최대 전력 수치이며 질문에 나온 사양 항목과는 다르다.",
                domain="hardware",
                query_style="same_model_fit_vs_power",
                source_group=group_id,
                is_synthetic_query=True,
            )
        )
        add_example(
            TripletExample(
                id=f"hwv2-cross-pwr-{idx:03d}",
                question=pwr_q,
                gold=[pwr_pt.payload["chunk_key"]],
                negative=fit_pt.payload["chunk_key"],
                negative_reason="같은 모델의 규격 문단은 질문에서 요청한 소비전력이나 최대 전력 한도를 제공하지 않는다.",
                domain="hardware",
                query_style="same_model_power_vs_fit",
                source_group=group_id,
                is_synthetic_query=True,
            )
        )
        if len(sampled_models) >= 180:
            break

    # 4) Stratified sibling-model contrast across all 8 hardware categories.
    by_component: dict[str, list[Point]] = defaultdict(list)
    for point in fit_points:
        if point.payload["chunk_key"] in eligible:
            by_component[str(point.payload["metadata"]["component"])].append(point)

    quotas = {
        "gpu": 70,
        "case": 70,
        "cpu": 65,
        "motherboard": 65,
        "cooler": 50,
        "psu": 55,
        "ram": 55,
        "storage": 30,
    }
    sibling_counter = 0
    for comp, quota in quotas.items():
        pool = by_component.get(comp, [])
        if len(pool) < 2:
            continue
        added_models = set()
        for pos_idx in rng.permutation(len(pool)):
            sibling_counter += 1
            point = pool[int(pos_idx)]
            model = _model_group(point)
            q_text = _fit_question(point, sibling_counter)
            if not q_text or model in added_models or text_fingerprint(q_text) in used_q:
                continue
            candidates = _different_model(point, pool)
            if len(candidates) < 2:
                continue
            neg = mine_hard_negative(
                q_text, [point.payload["chunk_key"]], candidates, reranker=reranker
            )
            added = add_example(
                TripletExample(
                    id=f"hwv2-sib-{comp}-{sibling_counter:04d}",
                    question=q_text,
                    gold=[point.payload["chunk_key"]],
                    negative=neg.payload["chunk_key"],
                    negative_reason=_mined_reason(f"sibling_{comp}_spec", neg),
                    domain="hardware",
                    query_style=f"sibling_{comp}_spec",
                    source_group=f"fit:{model}",
                    is_synthetic_query=True,
                )
            )
            if added:
                added_models.add(model)
            if len(added_models) >= quota:
                break

    # 5) GPU chipset reference power comparisons (80 chipsets).
    gpu_ref_pool = [p for p in gpu_power_points if p.payload["chunk_key"] in eligible]
    if len(gpu_ref_pool) >= 2:
        for idx, pos_i in enumerate(rng.permutation(len(gpu_ref_pool))[:80], start=1):
            point = gpu_ref_pool[int(pos_i)]
            chipset = point.payload["target"]
            q_text = (
                f"{chipset} 그래픽카드 칩셋의 제조사 공식 기준 소비전력(TBP/전력 W)은 얼마인가요?"
                if idx % 2
                else f"{chipset} 기준 그래픽카드 전력 사양(W)과 전력 표기 기준을 확인해 주세요."
            )
            neg = mine_hard_negative(
                q_text, [point.payload["chunk_key"]], gpu_ref_pool, reranker=reranker
            )
            add_example(
                TripletExample(
                    id=f"hwv2-gpuref-{idx:03d}",
                    question=q_text,
                    gold=[point.payload["chunk_key"]],
                    negative=neg.payload["chunk_key"],
                    negative_reason=_mined_reason("gpu_chipset_power", neg),
                    domain="hardware",
                    query_style="gpu_chipset_power",
                    source_group=f"gpuref:{point.payload['chunk_key']}",
                    is_synthetic_query=True,
                )
            )

    grouped = _group_shared_sources(examples, eligible)
    train_rows, val_rows = split_triplets_by_group(grouped, val_ratio=0.15, seed=seed)
    validation_gold = {key for row in val_rows for key in row.gold}
    initial_train_size = len(train_rows)
    train_rows, replaced = _isolate_validation_gold(
        train_rows,
        validation_gold,
        eligible,
        {
            **{f"sibling_{component}_spec": pool for component, pool in by_component.items()},
            "staging_authored": staging_pool,
            "staging_topic_probe": staging_pool,
            "gpu_chipset_power": gpu_ref_pool,
        },
        reranker,
    )
    audit = verify_zero_leakage(
        [*train_rows, *val_rows],
        valid_keys=valid_keys,
        reserved_questions=reserved_questions,
        reserved_passage_keys=reserved_keys,
    )
    return write_triplet_dataset(
        output_dir,
        train_rows,
        val_rows,
        audit=audit,
        extra_metadata={
            "domain": "hardware",
            "seed": seed,
            "eligible_corpus_points": len(eligible),
            "total_corpus_points": len(all_points),
            "validation_isolation": {
                "validation_gold_passages": len(validation_gold),
                "train_negatives_replaced_for_validation_gold_source_overlap": replaced,
                "train_rows_removed_for_validation_gold_source_overlap": initial_train_size
                - len(train_rows),
            },
            "seen_probe_passage_policy": "shared_reference_passages",
            "heldout_passage_policy": "excluded_by_key_source_url_or_normalized_text",
        },
    )


if __name__ == "__main__":
    manifest = build_hardware_finetune_dataset()
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
