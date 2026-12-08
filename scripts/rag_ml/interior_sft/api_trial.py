"""Exercise the real storefront over loopback with a disposable local MySQL store."""

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

import httpx
import mysql.connector

REPO = Path(__file__).resolve().parents[3]
WORK = REPO / "var/buildwise-interior/llama-sft"
MYSQL = Path(os.getenv("PROGRAMFILES", "C:/Program Files")) / "MySQL/MySQL Server 8.4/bin"


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def stop(process):
    if process.poll() is None:
        process.terminate()
        process.wait(timeout=30)


def wait_port(number, process, timeout=65):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and process.poll() is None:
        try:
            with socket.create_connection(("127.0.0.1", number), 1):
                return
        except OSError:
            time.sleep(0.4)
    raise RuntimeError(f"Local service failed to start on port {number}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        "--check-api",
        action="store_true",
        help="Exercise database, login and retrieval without loading a model",
    )
    p.add_argument("--run", default="epoch1")
    p.add_argument(
        "--sources", action="store_true", help="Run the separate synthetic source-display check"
    )
    args = p.parse_args()
    run = WORK / args.run
    with (
        tempfile.TemporaryDirectory(prefix="api-test-", dir=WORK) as tmp,
        ExitStack() as stack,
    ):
        tmp = Path(tmp)
        datadir = tmp / "mysql"
        pw = secrets.token_hex(24)
        init = tmp / "startup.sql"
        init.write_text(f"ALTER USER 'root'@'localhost' IDENTIFIED BY '{pw}';\n", "utf8")
        base = [str(MYSQL / "mysqld.exe"), "--no-defaults", f"--datadir={datadir}"]
        subprocess.run([*base, "--initialize-insecure"], check=True, capture_output=True)
        db_port = port()
        process = subprocess.Popen(
            [
                *base,
                "--no-monitor",
                "--bind-address=127.0.0.1",
                f"--port={db_port}",
                "--mysqlx=0",
                "--innodb-buffer-pool-size=64M",
                f"--init-file={init}",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        stack.callback(stop, process)
        wait_port(db_port, process)
        conn = mysql.connector.connect(host="127.0.0.1", port=db_port, user="root", password=pw)
        stack.callback(conn.close)
        init.unlink()
        with conn.cursor() as cur:
            cur.execute("CREATE DATABASE dev_database")
            for file in sorted((REPO / "backend/app/db/sql/interior/migrations").glob("*.sql")):
                sql = file.read_text("utf8")
                # This allocator option is TiDB-specific. The next MySQL AUTO_INCREMENT statement applies.
                sql = sql.replace("ALTER TABLE buildwise_interior.accounts AUTO_ID_CACHE = 2;", "")
                cur.execute(sql)
                while cur.nextset():
                    pass
            cur.execute(
                "INSERT INTO buildwise_interior.companies (company_id,name) VALUES (%s,%s)",
                (2026113001, "합성 상담 테스트 판매점"),
            )
            conn.commit()
        env = {
            **os.environ,
            "PARTS_MYSQL_HOST": "127.0.0.1",
            "PARTS_MYSQL_PORT": str(db_port),
            "PARTS_MYSQL_DATABASE": "dev_database",
            "PARTS_MYSQL_USER": "root",
            "PARTS_MYSQL_PASSWORD": pw,
            "BUILDWISE_INTERIOR_GENERATOR": "local-qlora",
            "BUILDWISE_RECORDER": "off",
            "OPENAI_API_KEY": "",
            "BUILDWISE_CONSULTATION_PROVIDER": "",
            "HF_HUB_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1",
            "PYTHONIOENCODING": "utf8",
            "PYTHONPATH": str(REPO / "backend"),
        }
        api_port = port()
        api = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(api_port),
                "--no-access-log",
            ],
            cwd=REPO / "backend",
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        stack.callback(stop, api)
        wait_port(api_port, api)
        session = str(uuid4())
        with httpx.Client(
            base_url=f"http://127.0.0.1:{api_port}",
            trust_env=False,
            timeout=150,
            headers={"X-Buildwise-Customer-Request": "1"},
        ) as client:
            r = client.post(
                "/api/customers/interior/signup",
                json={
                    "login_id": "synthetic-" + session,
                    "password": secrets.token_urlsafe(26),
                },
            )
            r.raise_for_status()
            questions = json.loads(
                Path(__file__).with_name("synthetic_questions.json").read_text("utf8")
            )["source_questions" if args.sources else "questions"]
            results = []
            for question in questions:
                trace = run / "inference.jsonl"
                before = trace.stat().st_size if trace.exists() else 0
                r = client.post(
                    "/api/interior-consult/messages",
                    json=dict(question=question, session_id=session, turn_id=str(uuid4())),
                )
                if args.check_api:
                    assert r.status_code == 503 and "로컬 가구 상담 모델" in r.json()["detail"], (
                        r.status_code
                    )
                    print(
                        "PASS signup, MySQL session, BGE retrieval and local-provider fail-closed response"
                    )
                    return
                r.raise_for_status()
                with trace.open("rb") as f:
                    f.seek(before)
                    calls = [json.loads(line) for line in f]
                assert calls and all(c["active"] for c in calls)
                results.append(
                    dict(
                        question=question,
                        http_status=r.status_code,
                        **r.json(),
                        calls=calls,
                    )
                )
                print("synthetic API turn", len(results), r.status_code, flush=True)
            history = client.get("/api/interior-consult/sessions/" + session + "/messages")
            history.raise_for_status()
            assert len(history.json()["messages"]) == 2 * len(questions)
            target = "synthetic_sources.json" if args.sources else "synthetic_api.json"
            (run / target).write_text(
                json.dumps(
                    dict(
                        is_synthetic=True,
                        store="disposable MySQL",
                        catalog="empty",
                        turns=results,
                    ),
                    ensure_ascii=False,
                    indent=2,
                ),
                "utf8",
            )


if __name__ == "__main__":
    main()
