"""로컬 상품 원본과 임시 SQLite를 사용하는 PC 상담 통합 점검. 외부 전송은 하지 않는다."""

import argparse
import json
import re
import sqlite3
import subprocess
from contextlib import closing
from unittest.mock import patch

from rubric import DATA, v7

# rubric과 grounding이 차례로 기존 실험 및 앱 경로를 등록한다.
# isort: split
import grounding as ground
from app.domains.hardware.pc_consultation import advisor, designer, parts_db, service

MODEL = "Qwen3.5-4B-Q4_K_M"
SHOP = parts_db.SHOP_COMPANY_ID


def generate(instruction, question, facts):
    root = ground.ROOT / "var/buildwise-interior/local-base"
    prompt = (
        f"<|im_start|>system\n{instruction}<|im_end|>\n<|im_start|>user\n"
        f"{facts}\n{question}<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
    )
    result = subprocess.run(
        [
            str(root / "llama-b13065/llama-completion"),
            "--offline",
            "-m",
            str(root / (MODEL + ".gguf")),
            "--no-display-prompt",
            "--no-conversation",
            "--no-warmup",
            "--no-escape",
            "-c",
            "2048",
            "-n",
            "100",
            "-t",
            "4",
            "--temp",
            "0",
            "-p",
            prompt,
        ],
        capture_output=True,
        text=True,
        timeout=240,
        check=True,
    )
    answer = result.stdout.split("<|im_end|>")[0].strip().removesuffix("[end of text]").strip()
    if not answer or "<|" in answer:
        raise ValueError("로컬 답변 형식 확인 필요")
    return answer


def catalog(conn, boards):
    conn.execute(
        "CREATE TABLE parts (company_id INTEGER, id INTEGER, data TEXT, PRIMARY KEY(company_id,id))"
    )
    fixture = v7.read(
        ground.ROOT / "backend/tests/hardware_workflow/fixtures/consultation_catalog.json"
    )
    records = v7.read(ground.ROOT / "data/hardware/docyx_compatibility.json")["parts"]
    selected = {d["model"] for d in boards}
    rows = [
        p
        | dict(
            company_id=SHOP,
            source_key=f"fixture-{p['id']}",
            price_status="test",
            price_basis=fixture["price_basis"],
            price_checked_at=None,
            model_number=None,
        )
        for p in fixture["parts"]
        if p["id"] in (101, 201, 302)
    ]
    for p in records:
        if p["category"] == "motherboard" and p["model_number"] in selected:
            rows.append(
                p
                | dict(
                    company_id=SHOP,
                    id=1000 + len(rows),
                    name=p["raw_name"],
                    price_status="unconfirmed",
                )
            )
    conn.executemany(
        "INSERT INTO parts VALUES(?,?,?)", [(SHOP, r["id"], json.dumps(r)) for r in rows]
    )
    conn.execute("PRAGMA query_only=ON")

    def read(company_id, *, part_ids=()):
        parts = []
        for key in part_ids:
            record = conn.execute(
                "SELECT data FROM parts WHERE company_id=? AND id=?", (company_id, key)
            ).fetchone()
            if record:
                parts.append(json.loads(record[0]))
        return parts_db.CatalogSnapshot(parts, [])

    return read, rows[3:]


def run(*, model):
    points = ground.reviewed_documents.manufacturer_points()
    boards = ground.offline_boards()
    with closing(sqlite3.connect(":memory:")) as conn:
        read, rows = catalog(conn, boards)
        if read(SHOP + 1, part_ids=[101]).parts or len(rows) != len(boards):
            raise ValueError("업체 범위 또는 적재 자료 확인 필요")
        with (
            patch.object(parts_db, "load_catalog", read),
            patch.object(advisor.llm, "settings", return_value={}),
            patch.object(advisor, "provider_key", return_value=None),
            patch.object(advisor, "_index", return_value=(points, None, None)),
            patch.object(advisor, "_reranker", return_value=None),
            patch.object(designer, "enabled", return_value=False),
        ):
            return consult(read, rows, points, model)


def consult(read, rows, points, model):
    matched = []
    missed = []
    for r in rows:
        part = read(SHOP, part_ids=[r["id"]]).parts[0]
        doc = ground.board_evidence(part, points)
        if not doc:
            raise ValueError("제조사 근거 확인 실패")
        question = doc["model"] + " 보드 메모리 규격과 램 슬롯 수 알려주세요."
        _, hits = advisor._retrieve(question, {})
        if any(s["chunk_key"] == doc["chunk"] and s["url"] == doc["url"] for s in hits):
            matched.append((r, doc, question))
        else:
            missed.append(doc["model"])
    if not matched:
        raise ValueError("해당 SKU 검색 실패")
    part, doc, question = matched[0]
    collected = []
    name = MODEL if model else "offline-fixture"

    def reply(_key, request):
        # 테스트 전용 전송 경계. 근거 검색, 견적 계산과 출력 검증은 앱이 담당한다.
        payload = json.loads(request["input"])
        current = payload["current"]
        prompt = payload["question"]
        if progress := current.get("quote_progress"):
            net = progress["subtotal_krw"]
            remain = progress["remaining_krw"]
            facts = f"현재 합계 {net:,}원, 남은 예산 {remain:,}원."
            instruction = "한국어로 현재 합계와 남은 예산을 주어진 원 단위 숫자대로 순서대로 한 문장으로 안내하세요."
            citations = []
            default = f"현재 합계는 {net:,}원이고 남은 예산은 {remain:,}원입니다."
        else:
            if current["selected"]["motherboard"]["model_number"] != doc["model"]:
                raise ValueError("상담 SKU 불일치")
            record = next(x for x in payload["evidence"] if x["chunk_key"] == doc["chunk"])
            facts = record["text"]
            instruction = "제공된 설명서만 보고 DDR 세대와 램 슬롯 수만 짧은 한국어 한 문장으로 답하세요. 슬롯 수는 숫자로 쓰세요."
            citations = [doc["chunk"]]
            default = f"DDR{doc['board']} 메모리를 지원하고 슬롯은 {part['specs']['memory_slots']}개입니다."
        answer = generate(instruction, prompt, facts) if model else default
        collected.append(dict(question=prompt, answer=answer, citations=citations))
        body = dict(
            text=answer,
            grounding="documents" if citations else "catalog",
            intent="chat",
            amount=None,
            citations=citations,
        )
        return dict(
            status="completed",
            model=name,
            id="resp_offline",
            output=[
                dict(
                    type="message",
                    role="assistant",
                    content=[dict(type="output_text", text=json.dumps(body))],
                )
            ],
        )

    survey = dict(
        mode="new",
        budget=1200000,
        purposes=["gaming"],
        resolution="qhd",
        frameRate="60",
        workScale="basic",
        owned={},
        problems=[],
    )
    owned = survey | dict(
        mode="replacement",
        owned={"motherboard": {"part_id": part["id"], "name": part["name"]}},
        _design={"reasons": {"ram": "메모리 확인"}},
    )
    with (
        patch.object(advisor, "MODEL", name),
        patch.object(advisor, "request_model", side_effect=reply),
    ):
        first = service.chat(question, owned, {}, [])
        second = service.chat(
            "선택한 부품 합계와 남은 예산 얼마예요?",
            survey,
            {"cpu": 101, "motherboard": 201, "ram": 302},
            [],
        )
    text = first["text"]
    if not (
        any(x["chunk_key"] == doc["chunk"] for x in first["sources"])
        and f"DDR{doc['board']}" in text.upper()
        and re.search(rf"(?<!\d){part['specs']['memory_slots']}\s*(?:개|슬롯)", text)
    ):
        raise ValueError(("자료 대조 실패", text))
    numbers = [int(x) for x in re.findall(r"(\d+)\s*원", second["text"].replace(",", ""))]
    if numbers != [390000, 810000] or second["sources"]:
        raise ValueError(("합계·남은 예산 대조 실패", second["text"]))
    return dict(
        model=name, source="offline-sqlite", matched=len(matched), missed=missed, answers=collected
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", action="store_true")
    args = parser.parse_args()
    report = run(model=args.model)
    print(json.dumps(report, ensure_ascii=False))
    if args.model:
        v7.frozen(DATA / "offline-check.json", report, False)
