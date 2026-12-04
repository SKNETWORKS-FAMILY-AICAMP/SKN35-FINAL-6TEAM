"""Run against a disposable MySQL instance using BUILDWISE_TEST_MYSQLD=/path/to/bin/mysqld."""

import json
import os
import subprocess
import tempfile
import time
from contextlib import closing
from pathlib import Path

import mysql.connector
import pytest
from fastapi.testclient import TestClient

from app.companies import policy_documents
from app.companies.policy_documents_cli import main
from app.domains.interior.consultation.__main__ import main as interior_consultation
from app.main import create_app

FIXTURES = Path(__file__).resolve().parents[3] / "data/fixtures/company_policies"
SQL = Path(__file__).resolve().parents[2] / "app/db/sql"


@pytest.fixture
def policy_db(tmp_path, monkeypatch):
    executable = os.getenv("BUILDWISE_TEST_MYSQLD")
    if not executable:
        pytest.skip("별도 MySQL 실행 파일을 BUILDWISE_TEST_MYSQLD로 지정해 실행")
    mysqld = Path(executable).resolve(strict=True)
    # Unix socket paths have a much smaller limit than ordinary filesystem paths.
    with tempfile.TemporaryDirectory(prefix="bw-policy-", dir="/tmp") as socket_dir:
        socket = Path(socket_dir) / "db.sock"
        data = Path(socket_dir) / "data"
        args = [
            str(mysqld),
            "--no-defaults",
            f"--basedir={mysqld.parents[1]}",
            f"--datadir={data}",
            f"--log-error={tmp_path / 'mysql.log'}",
            "--innodb-buffer-pool-size=32M",
        ]
        subprocess.run([*args, "--initialize-insecure"], check=True, timeout=90)
        with subprocess.Popen(
            [*args, "--skip-networking", "--mysqlx=OFF", "--skip-log-bin", f"--socket={socket}"]
        ) as server:
            try:

                def connect():
                    return mysql.connector.connect(user="root", unix_socket=str(socket))

                deadline = time.monotonic() + 30
                while True:
                    try:
                        connection = connect()
                        break
                    except mysql.connector.Error:
                        if server.poll() is not None or time.monotonic() > deadline:
                            raise
                        time.sleep(0.1)
                with closing(connection) as conn, conn.cursor() as cursor:
                    cursor.execute("CREATE DATABASE dev_database")
                    cursor.execute("CREATE DATABASE buildwise_interior")
                    for migration in (
                        "migrations/012_add_workflow_events.sql",
                        "migrations/013_add_common_operations.sql",
                        "interior/migrations/001_create_workflow_events.sql",
                        "interior/migrations/002_add_common_operations.sql",
                    ):
                        cursor.execute((SQL / migration).read_text(encoding="utf-8"))
                        while cursor.nextset():
                            pass
                monkeypatch.setattr(policy_documents, "get_connection", connect)
                monkeypatch.setenv("BUILDWISE_POLICY_ROOT", str(tmp_path / "documents"))
                monkeypatch.setenv("BUILDWISE_RECORDER", "off")
                yield connect
            finally:
                server.terminate()


def test_published_policies_reach_only_the_selected_sellers_consultation(
    policy_db, tmp_path, capsys
):
    question = "배송비 얼마예요?"

    def publish(domain, company_id, seller, path):
        args = [
            "publish",
            "--domain",
            domain,
            "--company-id",
            str(company_id),
            "--company-name",
            f"가상 판매사 {seller}",
            "--file",
            str(path),
        ]
        assert main(args) == 0
        capsys.readouterr()
        return json.loads(path.read_text(encoding="utf-8"))

    def consult(domain, company_id, query=question):
        args = ["consult", "--domain", domain, "--company-id", str(company_id), "-q", query]
        assert main(args) == 0
        return capsys.readouterr().out

    def shipping_fixture(filename, **changes):
        doc = json.loads((FIXTURES / "seller_a_shipping.json").read_text(encoding="utf-8"))
        path = tmp_path / filename
        path.write_text(json.dumps(doc | changes, ensure_ascii=False), encoding="utf-8")
        return path

    with TestClient(create_app()) as client:
        sessions = "/api/pc-consult/sessions"
        started = client.post(sessions)
        assert started.status_code == 201
        messages = f"{sessions}/{started.json()['session_id']}/messages"

        def ask(query):
            reply = client.post(messages, json={"text": query})
            assert reply.status_code == 200
            return reply.json()

        missing = ask(question)
        assert missing["sources"] == [] and "확인" in missing["text"]

        a = publish("hardware", 1, "A", FIXTURES / "seller_a_shipping.json")
        b = publish("hardware", 202, "B", FIXTURES / "seller_b_shipping.json")
        install = publish("hardware", 1, "A", FIXTURES / "seller_a_installation.json")
        c = publish(
            "interior",
            1,
            "C",
            shipping_fixture(
                "interior-c.json",
                title="가상 판매사 C 배송비 시험 정책",
                text="가상 판매사 C의 기본 배송비는 9,000원입니다.",
                source_url="https://seller-c.example/policies/shipping",
            ),
        )
        for domain, company_id, doc in (
            ("hardware", 1, a),
            ("hardware", 202, b),
            ("interior", 1, c),
        ):
            reply = consult(domain, company_id)
            assert doc["text"] in reply and doc["source_url"] in reply
            assert all(other["source_url"] not in reply for other in (a, b, c) if doc != other)
        assert "source_url" not in install
        installation_question = "설치비 얼마예요?"
        own_installation = consult("hardware", 1, installation_question)
        assert "20,000원" in own_installation
        assert f"{install['title']} (v1)" in own_installation
        assert "https://" not in own_installation
        missing_installation = consult("hardware", 202, installation_question)
        assert (
            install["title"] not in missing_installation and "20,000원" not in missing_installation
        )

        empty_index = tmp_path / "unused-furniture-index"
        assert (
            interior_consultation(
                ["consult", "--company-id", "1", "-q", question, "--index-path", str(empty_index)]
            )
            == 0
        )
        furniture_reply = capsys.readouterr().out
        assert c["text"] in furniture_reply and c["source_url"] in furniture_reply
        assert all(doc["title"] not in furniture_reply for doc in (a, b, install))
        assert all(doc["source_url"] not in furniture_reply for doc in (a, b))
        assert not empty_index.exists()

        for query, doc in ((question, a), (installation_question, install)):
            answer = ask(query)
            assert doc["text"] in answer["text"]
            assert answer["sources"] == [
                {"title": doc["title"] + " (v1)", "url": doc.get("source_url", "")}
            ]
            assert answer["sources"] == answer["messages"][-1]["sources"]

        updated = shipping_fixture(
            "a-v2.json",
            version=2,
            text="가상 판매사 A의 기본 배송비는 2,000원입니다.",
            source_url="https://seller-a.example/policies/shipping-v2",
        )
        v2 = publish("hardware", 1, "A", updated)
        publish("hardware", 1, "A", updated)
        revised = ask(question)
        assert v2["text"] in revised["text"]
        assert revised["sources"] == [{"title": v2["title"] + " (v2)", "url": v2["source_url"]}]
        assert b["text"] in consult("hardware", 202)
        assert c["text"] in consult("interior", 1)
        assert "https://" not in consult("hardware", 909)

    with closing(policy_db()) as conn, conn.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM dev_database.documents WHERE company_id=%s AND kind=%s",
            (1, "policy_shipping_fee"),
        )
        assert cursor.fetchone() == (2,)
