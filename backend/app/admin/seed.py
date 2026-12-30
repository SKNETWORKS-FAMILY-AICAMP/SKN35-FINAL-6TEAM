"""어드민 시연 데이터 만들기 (빌드와이즈 · 가상 고객 · 지난 30일 기록).

    cd backend
    .venv/Scripts/python -X utf8 -m app.admin.seed --reset --openai-recent 0   # 과금 없이 전부 로컬 규칙
    .venv/Scripts/python -X utf8 -m app.admin.seed --reset                     # 최근 12건만 OpenAI(과금)
    .venv/Scripts/python -X utf8 -m app.admin.seed --reset --storefront interior --openai-recent 0  # 가구 판매점

"추가만" 방식(2026-11-24):
- 손님·상담·메시지·부품·결제는 팀 테이블과 같은 칼럼의 로컬 사본(users·consultations·messages·parts·quotes·quote_items)에 쓴다.
- 직원·부서·인계·이슈·욕설·차단·문서·정책·이벤트는 admin_ 테이블에 쓴다.
- 부품은 TiDB 실제 부품 스냅샷(parts_source), 손님은 모두 가상.
- 계정·고정 인증번호는 docs/admin/README.md 에 적는다(시연용 테스트 값).
"""

import argparse
import json
import os
import random
from datetime import UTC, datetime, timedelta

from app.admin import (
    company_policy_rag,
    parts_source,
    pipeline,
    scenarios,
    security,
    seed_interior,
    store,
)
from app.admin.departments import seed_departments
from app.core.config import REPO_ROOT

DEMO_PASSWORD = "buildwise-demo-1234"  # 시연용 테스트 비밀번호 (실제 서비스 비밀번호 아님)
DOCS = REPO_ROOT / "data" / "admin" / "seed" / "company_documents.json"

STAFF = [
    ("admin_bw", "김관리 (관리자)", "ADMIN", "CENTER"),
    ("tech_bw", "이기술 (기술지원)", "AGENT", "CONSULT"),
    ("as_bw", "박교환 (AS·교환)", "AGENT", "CONSULT"),
    ("claim_bw", "최대응 (클레임)", "AGENT", "CONSULT"),
    ("sales_bw", "정영업 (영업 후속)", "AGENT", "SALES"),
    ("intake_bw", "한접수 (접수)", "AGENT", "CONSULT"),
]
INVITE = ("BW-DEMO-AGENT", "AGENT", "CONSULT")  # 고정 인증번호 (설계 결정 #1)
DEFAULT_SPEC = {"customers": 18, "days": 30, "daily": (2, 5)}

PURCHASE_TALK = [
    ("user", "견적 추천받은 구성 그대로 결제할게요."),
    ("assistant", "결제가 완료되었습니다. 출고 일정은 문자로 안내드리겠습니다."),
]
# 팀 PC 상담이 저장하는 설문 모양(app/contracts/pc_consult.py 의 Survey)과 같은 칸만 쓴다.
# 어드민의 "PC 용도와 예산" 표가 이 설문을 먼저 읽는다.
SURVEY_PURPOSES = {"게이밍": ["gaming"], "작업용": ["image", "video"], "사무용": ["other"]}
NEW_BUILD = ["cpu", "motherboard", "ram", "gpu", "storage", "psu", "case", "cooler"]
UPGRADES = [
    ["gpu"],
    ["ram"],
    ["storage"],
    ["gpu", "psu"],
    ["cpu", "motherboard", "ram"],
    ["cooler"],
    ["storage"],
]

# --reset 때 지우는 테이블 (로컬 시연 DB 파일 전용이므로 팀 테이블 사본도 함께 지운다)
_ALL_TABLES = (
    "admin_interior_records",
    "admin_team_quote_map",
    "admin_events",
    "admin_settings",
    "admin_documents",
    "admin_user_blocks",
    "admin_abuse_flags",
    "admin_ticket_logs",
    "admin_tickets",
    "admin_handoffs",
    "admin_consultation_status",
    "admin_sessions",
    "admin_invite_codes",
    "admin_staff",
    "admin_departments",
    "quote_items",
    "quotes",
    "parts",
    "messages",
    "consultations",
    "users",
    # 11-23 방식(팀 테이블에 칼럼을 더하던 옛 스키마)의 테이블
    "activity_events",
    "company_documents",
    "user_blocks",
    "abuse_flags",
    "ticket_logs",
    "tickets",
    "handoffs",
    "company_invite_codes",
    "staff_sessions",
    "departments",
    "companies",
)


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def reset(connection) -> None:
    drops = " ".join(f"DROP TABLE IF EXISTS {name};" for name in _ALL_TABLES)
    connection.executescript(f"PRAGMA foreign_keys = OFF; {drops} PRAGMA foreign_keys = ON;")


# 시연 안전재고 기준 (2026-12-30). 화면 설명과 같은 값을 쓴다.
MIN_SAFETY_STOCK = 10
SAFETY_COVER = 3


def load_parts(connection) -> None:
    """팀 parts 사본에 TiDB 부품 스냅샷을 넣는다 (quote_items.part_id 가 가리킬 대상)."""
    parts, _ = parts_source.load()
    with store.transaction(connection):
        connection.executemany(
            """INSERT OR IGNORE INTO parts
                   (part_id, category, brand, name, model_number, specs,
                    current_price, stock_quantity, image_url)
               VALUES (?, ?, ?, ?, ?, '{}', ?, ?, ?)""",
            [
                (
                    p["part_id"],
                    p["category"],
                    p["brand"],
                    parts_source.display_name(p["name"]),
                    p.get("model_number"),
                    p["price"],
                    p.get("stock", 0),
                    p.get("image_url"),
                )
                for p in parts
            ],
        )


def seed_stock_settings(connection) -> None:
    """시연용 안전재고·발주 단위 (2026-12-30 사용자 지적으로 다시 잡음).

    팀 parts 표에는 안전재고 칸이 없어, 어드민이 정하기 전에는 모든 상품이 '미등록'이다.
    기준은 판매점에서 흔히 쓰는 식을 따른다. 판매가 많은 상품일수록 더 쌓아 둔다.

        안전재고 = 최근 판매 수량 × 3 (최소 10개)
        발주 단위 = 안전재고를 10개 단위로 올림 (최소 10개)

    재고 변동 기록도 함께 넣는다. 팀 parts.stock_quantity 는 거의 모두 30 인 기본값이라
    그대로 쓰면 모든 상품이 같은 수량이 된다. 그래서 '처음 입고 → 판매 차감 → 실사 조정'
    순서로 어드민 입출고를 남기고, 화면의 현재고는 그 합으로 읽는다.

    전에는 '현재고 + 8'처럼 부족을 억지로 만들었는데, 현재고를 보고 안전재고를 정하는 것은
    거꾸로라 기준이 될 수 없다. 이제는 판매량만 보고 정하고, 부족 여부는 그 결과로 드러난다.
    세 번째마다 한 종은 일부러 등록하지 않아, 상품 관리 화면의 등록 흐름을 보여 준다.
    """
    # 재고 표(admin_stock_items)는 업무 표라 따로 만든다.
    from app.admin.work import audit

    audit.init_schema(connection)
    sold = {
        row["part_id"]: int(row["qty"] or 0)
        for row in connection.execute(
            "SELECT part_id, SUM(quantity) AS qty FROM quote_items GROUP BY part_id"
        ).fetchall()
    }
    rows = connection.execute(
        "SELECT part_id, stock_quantity FROM parts ORDER BY part_id"
    ).fetchall()
    items, moves = [], []
    when = store.now()
    for index, row in enumerate(rows):
        if index % 3 == 2:
            continue  # 미등록으로 남긴다
        part_id = row["part_id"]
        sold_qty = sold.get(part_id, 0)
        safety = max(MIN_SAFETY_STOCK, sold_qty * SAFETY_COVER)
        items.append((part_id, safety, max(10, -(-safety // 10) * 10)))

        # 처음 입고: 팀이 가진 수량을 그대로 받은 것으로 본다.
        opened = int(row["stock_quantity"] or 0)
        if opened:
            moves.append((part_id, opened, "처음 입고", f"seed:open:{part_id}", when))
        # 결제된 견적만큼 빠져나간 기록.
        if sold_qty:
            moves.append((part_id, -sold_qty, "결제 견적 출고", f"seed:sold:{part_id}", when))
        # 실사 조정: 상품마다 다른 사유로 수량이 흩어진 상태를 만든다.
        adjust = (part_id * 7) % 31 - 12
        if adjust:
            reason = "재고 실사 조정" if adjust > 0 else "불량 반품 폐기"
            moves.append((part_id, adjust, reason, f"seed:adjust:{part_id}", when))
    with store.transaction(connection):
        connection.executemany(
            "INSERT OR IGNORE INTO admin_stock_items (part_id, safety_stock, order_qty) VALUES (?, ?, ?)",
            items,
        )
        connection.executemany(
            """INSERT OR IGNORE INTO admin_stock_moves
                   (part_id, delta, reason, source_ref, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            moves,
        )


def make_staff(connection, spec: dict, rng: random.Random) -> dict:
    """부서·직원·인증번호(admin_)와 가상 손님(팀 users 사본)을 만든다."""
    with store.transaction(connection):
        seed_departments(connection)
        staff = {}
        hashed = security.hash_password(DEMO_PASSWORD)
        for login, name, role, dept in STAFF:
            staff[dept if role == "AGENT" else "ADMIN"] = connection.execute(
                """INSERT INTO admin_staff (login_id, password_hash, display_name, role, department_code, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (login, hashed, name, role, dept, store.now()),
            ).lastrowid
        code, role, dept = INVITE
        connection.execute(
            "INSERT INTO admin_invite_codes (code, role, department_code, created_by, created_at) VALUES (?, ?, ?, ?, ?)",
            (code, role, dept, staff["ADMIN"], store.now()),
        )
        joined = iso(datetime.now(UTC) - timedelta(days=spec["days"] + 5))
        customers = [
            connection.execute(
                "INSERT INTO users (display_name, created_at) VALUES (?, ?)", (name, joined)
            ).lastrowid
            for name in rng.sample(scenarios.CUSTOMER_NAMES, spec["customers"])
        ]
    return {"staff": staff, "customers": customers}


def add_documents(connection, shop: dict, storefront: str = "pc") -> None:
    """회사 문서를 넣는다. 가구 판매점은 가구 낱말로 쓴 제 문서를 쓴다 (2026-12-30)."""
    key = "buildwise-interior" if storefront == "interior" else "buildwise-demo"
    docs = json.loads(DOCS.read_text(encoding="utf-8"))[key]
    for doc in docs:
        with store.transaction(connection):
            doc_id = connection.execute(
                "INSERT INTO admin_documents (title, kind, content, uploaded_by, updated_at) VALUES (?, ?, ?, ?, ?)",
                (doc["title"], doc["kind"], doc["content"], shop["staff"]["ADMIN"], store.now()),
            ).lastrowid
        company_policy_rag.index_document(connection, doc_id)


def progress_ticket(
    connection, shop: dict, ticket_id: int, rng: random.Random, created: datetime, age_days: float
) -> None:
    """오래된 티켓일수록 담당 지정 → 처리 중 → 완료로 진행시킨다(처리 이력 시연)."""
    code = connection.execute(
        "SELECT department_code FROM admin_tickets WHERE ticket_id = ?", (ticket_id,)
    ).fetchone()[0]
    agent = shop["staff"].get(code)
    if not agent or age_days < 0.6:
        return
    name = connection.execute(
        "SELECT display_name FROM admin_staff WHERE staff_id = ?", (agent,)
    ).fetchone()[0]
    steps = [("IN_PROGRESS", "담당 지정 후 처리 시작", 0.15)]
    if age_days > 2 or rng.random() < 0.4:
        steps.append(
            (
                "DONE",
                rng.choice(
                    [
                        "손님 안내 완료",
                        "교환 접수 완료",
                        "원격 점검으로 해결",
                        "보상 기준 안내 후 종결",
                        "견적 재발송 완료",
                    ]
                ),
                rng.uniform(0.3, 2.5),
            )
        )
    with store.transaction(connection):
        connection.execute(
            "UPDATE admin_tickets SET assignee_staff_id = ? WHERE ticket_id = ?", (agent, ticket_id)
        )
        for status, memo, after_days in steps:
            when = iso(created + timedelta(days=min(after_days, age_days * 0.9)))
            connection.execute(
                "UPDATE admin_tickets SET status = ?, closed_at = ? WHERE ticket_id = ?",
                (status, when if status == "DONE" else None, ticket_id),
            )
            connection.execute(
                """INSERT INTO admin_ticket_logs (ticket_id, actor_type, actor_id, actor_name, action, memo, created_at)
                   VALUES (?, 'STAFF', ?, ?, 'UPDATED', ?, ?)""",
                (ticket_id, agent, name, f"상태 → {status} · {memo}", when),
            )


def pc_survey(purpose: str, new_build: bool, rng: random.Random) -> dict:
    """시연 상담에 담을 설문. 팀 설문과 같은 칸만 쓰고 보유 부품은 비워 둔다."""
    kind = next((key for key in SURVEY_PURPOSES if key in purpose), "사무용")
    return {
        "mode": "new" if new_build else "replacement",
        "budget": rng.choice([800_000, 1_500_000, 2_500_000] if new_build else [400_000, 900_000]),
        "purposes": SURVEY_PURPOSES[kind],
        "resolution": "qhd" if kind == "게이밍" else "fhd",
        "frameRate": "144" if kind == "게이밍" else "60",
        "workScale": "large" if kind == "작업용" else "basic",
        "problems": [],
        "problemNote": "",
        "owned": {},
    }


def build_history(
    connection, shop: dict, spec: dict, openai_recent: int, rng: random.Random
) -> dict:
    now = datetime.now(UTC)
    plan = []
    for day in range(spec["days"], -1, -1):
        for _ in range(rng.randint(*spec["daily"])):
            start = now - timedelta(
                days=day, hours=rng.uniform(0.3, 10), minutes=rng.randint(0, 59)
            )
            if start >= now - timedelta(minutes=20):
                continue
            plan.append((start, "support" if rng.random() < 0.45 else "purchase"))
    plan.sort()
    support_total = sum(1 for _, k in plan if k == "support")
    support_seen = 0
    counts = {"consultations": 0, "quotes": 0, "tickets": 0, "openai": 0, "local": 0}
    for start, kind in plan:
        user_id = rng.choice(shop["customers"])
        if kind == "purchase":
            categories = NEW_BUILD if rng.random() < 0.45 else rng.choice(UPGRADES)
            purpose = (
                "게이밍 PC 신규 조립"
                if len(categories) > 4
                else rng.choice(
                    ["게이밍 PC 업그레이드", "작업용 PC 업그레이드", "사무용 PC 업그레이드"]
                )
            )
            survey = pc_survey(purpose, len(categories) > 4, rng)
            cid = pipeline.start_consultation(
                connection,
                user_id,
                purpose,
                {"categories": categories, "budget": survey["budget"], "survey": survey},
                started_at=iso(start),
            )
            for n, (role, text) in enumerate(PURCHASE_TALK):
                pipeline.add_message(
                    connection, cid, role, text, created_at=iso(start + timedelta(minutes=3 + n))
                )
            if rng.random() < 0.78:
                pipeline.record_quote(
                    connection,
                    user_id,
                    "NEW_BUILD" if len(categories) > 4 else "UPGRADE",
                    scenarios.quote_items(categories, rng),
                    f"PAY-BW-{start:%m%d%H%M%S}-{rng.randint(10, 99)}",
                    paid_at=iso(start + timedelta(minutes=6)),
                    goal=survey,
                )
                counts["quotes"] += 1
            ended = iso(start + timedelta(minutes=7))
            with store.transaction(connection):
                pipeline._set_consultation_status(connection, cid, "COMPLETED", ended, ended)
        else:
            support_seen += 1
            scenario = rng.choice(scenarios.SCENARIOS)
            if scenario["quote"] and rng.random() < 0.7:  # 며칠 전 산 부품에 대한 AS·클레임 상담
                paid = start - timedelta(days=rng.randint(1, 5))
                pipeline.record_quote(
                    connection,
                    user_id,
                    "UPGRADE",
                    scenarios.quote_items(scenario["quote"], rng),
                    f"PAY-BW-{paid:%m%d%H%M%S}-S{rng.randint(10, 99)}",
                    paid_at=iso(paid),
                )
                counts["quotes"] += 1
            cid = pipeline.start_consultation(
                connection,
                user_id,
                scenario["purpose"],
                {"categories": scenario["categories"], "budget": scenario["budget"]},
                started_at=iso(start),
            )
            for n, (role, text) in enumerate(scenario["messages"]):
                pipeline.add_message(
                    connection,
                    cid,
                    role,
                    text,
                    created_at=iso(start + timedelta(minutes=2 + n * 2)),
                )
            use_openai = support_seen > support_total - openai_recent
            os.environ["BUILDWISE_ADMIN_AGENT_PROVIDER"] = "openai" if use_openai else "local"
            ended = start + timedelta(minutes=10)
            result = pipeline.finish_consultation(connection, cid, ended_at=iso(ended))
            counts["openai" if result["triage_by"].startswith("openai") else "local"] += 1
            counts["tickets"] += 1
            progress_ticket(
                connection,
                shop,
                result["ticket_id"],
                rng,
                ended,
                (now - ended).total_seconds() / 86400,
            )
        counts["consultations"] += 1
    os.environ.pop("BUILDWISE_ADMIN_AGENT_PROVIDER", None)
    # 진행 중 상담 2건 (실시간 숫자·2D 오피스 접수 창구용)
    for scenario in rng.sample(scenarios.SCENARIOS, 2):
        cid = pipeline.start_consultation(
            connection,
            rng.choice(shop["customers"]),
            scenario["purpose"],
            {"categories": scenario["categories"], "budget": scenario["budget"]},
        )
        pipeline.add_message(connection, cid, *scenario["messages"][0])
    return counts


def build(
    connection,
    *,
    spec: dict | None = None,
    openai_recent: int = 0,
    seed: str = "buildwise",
    storefront: str = "pc",
) -> dict:
    """빈 DB 에 시연 데이터 전체를 만든다 (테스트도 이 함수를 쓴다)."""
    spec = {**DEFAULT_SPEC, **(spec or {})}
    rng = random.Random(seed)
    store.init_schema(connection)
    if storefront != "interior":
        load_parts(connection)  # 가구 판매점은 PC 부품 표를 쓰지 않는다
        seed_stock_settings(connection)
    shop = make_staff(connection, spec, rng)
    add_documents(connection, shop, storefront)
    if storefront == "interior":
        return seed_interior.build_history(connection, shop, spec, rng, iso, datetime.now(UTC))
    return build_history(connection, shop, spec, openai_recent, rng)


def main() -> None:
    parser = argparse.ArgumentParser(description="어드민 시연 데이터 만들기")
    parser.add_argument(
        "--reset", action="store_true", help="로컬 시연 SQLite 데이터를 지우고 다시 만듦"
    )
    parser.add_argument(
        "--storefront",
        choices=("pc", "interior"),
        default="pc",
        help="어느 판매점의 시연 DB 를 만들지 (가구는 admin_interior_demo.sqlite3)",
    )
    parser.add_argument(
        "--openai-recent",
        type=int,
        default=12,
        help="가장 최근 지원 상담 몇 건을 OpenAI 에이전트로 처리할지 (0=과금 없음)",
    )
    args = parser.parse_args()
    store.set_storefront(args.storefront)
    connection = store.connect()
    try:
        if args.reset:
            reset(connection)
        store.init_schema(connection)
        if connection.execute("SELECT COUNT(*) FROM admin_staff").fetchone()[0]:
            print("이미 데이터가 있습니다. 다시 만들려면 --reset 을 붙이세요.")
            return
        counts = build(connection, openai_recent=args.openai_recent, storefront=args.storefront)
        print(f"빌드와이즈: {counts}")
        print(f"완료 → {store.database_path()}")
    finally:
        connection.close()


if __name__ == "__main__":
    main()
