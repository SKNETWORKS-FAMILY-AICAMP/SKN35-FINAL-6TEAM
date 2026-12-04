"""설문에서 견적까지 추천대로 고르며 단계마다 걸린 시간을 잰다. 서버를 따로 띄우지 않는다.

앱을 그 자리에서 띄워(TestClient) 화면이 부르는 순서대로 API 를 부르고, 한 단계의 시간이
모델 호출, DB 읽기, 호환 검사, 문서 조회 가운데 어디서 쓰였는지 나눠 적는다.
안쪽 함수의 시간은 바깥 함수에서 뺀다. 제품 코드는 바꾸지 않고 실행하는 동안만 함수를 감싼다.

실제 모델을 부르고 공용 DB 를 읽는다(쓰지 않는다). 상담 기록도 남기지 않는다.

    PYTHONPATH=backend uv run --directory backend --frozen \
        python ../scripts/voice/bench_flow.py --out flow.json --budget 3000000
"""

import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

local = threading.local()
lock = threading.Lock()
totals: dict[str, list[float]] = {}


def wrap(module, name: str, label: str) -> None:
    original = getattr(module, name)

    def timed(*args, **kwargs):
        stack = getattr(local, "stack", None)
        if stack is None:
            stack = local.stack = []
        start = time.perf_counter()
        stack.append(0.0)
        try:
            return original(*args, **kwargs)
        finally:
            spent = time.perf_counter() - start
            inner = stack.pop()
            if stack:
                stack[-1] += spent
            with lock:
                entry = totals.setdefault(label, [0, 0.0])
                entry[0] += 1
                entry[1] += spent - inner

    setattr(module, name, timed)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, help="단계별 값을 적을 JSON 파일")
    parser.add_argument("--budget", type=int, default=3_000_000)
    args = parser.parse_args()

    os.environ.pop("BUILDWISE_RECORDER", None)
    from fastapi.testclient import TestClient

    from app.domains.hardware.pc_consultation import advisor, designer, service
    from app.main import create_app

    wrap(advisor, "_request_openai", "모델")
    wrap(service, "_read", "DB")
    wrap(service, "_evaluate", "검사")
    wrap(designer, "documents", "문서")
    app = create_app()
    if app.state.pc_recorder is not None:
        print("상담 기록이 켜져 있어 멈춥니다.", file=sys.stderr)
        return 1
    client = TestClient(app)
    session = client.post("/api/pc-consult/sessions").json()["session_id"]
    base = f"/api/pc-consult/sessions/{session}"
    deadline = time.time() + 120
    while time.time() < deadline and not advisor._start_index()[1].done():
        time.sleep(0.5)

    survey = {
        "mode": "new",
        "budget": args.budget,
        "purposes": ["gaming"],
        "resolution": "qhd",
        "frameRate": "144",
        "workScale": "basic",
        "problems": [],
        "problemNote": "",
        "owned": {},
    }
    log: list[dict] = []

    def call(label: str, path: str, body: dict):
        totals.clear()
        start = time.perf_counter()
        response = client.post(base + path, json=body)
        wall = time.perf_counter() - start
        parts = {name: {"calls": int(n), "s": round(s, 2)} for name, (n, s) in totals.items()}
        rest = round(wall - sum(part["s"] for part in parts.values()), 2)
        log.append(
            {
                "label": label,
                "status": response.status_code,
                "s": round(wall, 2),
                "parts": parts,
                "rest": rest,
            }
        )
        detail = " ".join(f"{name} {p['s']:.2f}초({p['calls']})" for name, p in parts.items())
        print(
            f"{label:20} {response.status_code} {wall:6.2f}초 | {detail} | 나머지 {rest:.2f}초",
            flush=True,
        )
        return response.status_code, response.json()

    def save() -> None:
        Path(args.out).write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")

    code, plan = call("설계", "/plan", {"survey": survey})
    if code != 200:
        print(plan)
        save()
        return 1
    selected: dict[str, int] = {}
    prices: dict[str, int] = {}
    for step in plan["steps"]:
        # 화면의 categoryBudget 과 같은 셈이다: 남은 예산에서 뒤 부품 몫을 뺀다.
        reserve = sum(
            plan["allocations"].get(other, 0)
            for other in plan["steps"]
            if other != step and other not in selected
        )
        body = {
            "survey": survey,
            "selected": selected,
            "category": step,
            "budget": max(0, args.budget - sum(prices.values()) - reserve),
        }
        code, data = call(f"후보 {step}", "/candidates", body)
        if code != 200:
            print(str(data)[:300])
            break
        pool = [item for item in data["passed"] if item.get("recommended")] or data["passed"]
        if not pool:
            print("통과한 후보 없음", data["criteria"])
            break
        selected[step] = pool[0]["part"]["part_id"]
        prices[step] = pool[0]["part"]["current_price"]
    if len(selected) == len(plan["steps"]):
        code, quote = call(
            "견적", "/quotes", {"survey": survey, "selected": selected, "version": 1}
        )
        print("합계", quote.get("total_amount") if code == 200 else str(quote)[:200])
    print("전체", round(sum(entry["s"] for entry in log), 1), "초")
    save()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
