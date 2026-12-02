"""등록 모듈의 값 전달을 검증합니다. 실제 DB에서는 SELECT 검사만 실행합니다."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

sys.dont_write_bytecode = True
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
MODULE_ROOT = Path(__file__).resolve().parent
TEST_ROOT = MODULE_ROOT.parent
sys.path[:0] = [str(TEST_ROOT), str(TEST_ROOT / "common")]
from config import PROJECT_PATH  # noqa: E402
from flow_report import enrich_report, print_connections  # noqa: E402
from report_excel import export_junit_excel  # noqa: E402
from reporting import get_repository_branch_name, new_report_identity  # noqa: E402
from runtime import get_test_python, validate_project_layout, validate_python_runtime  # noqa: E402

MYSQL_READ = "MySQLTests::test_compatibility_read_resolves_source_from_original_evidence"


def build_targets(root: Path, definitions: list[dict]) -> list[str]:
    targets = []
    for entry in definitions:
        path = (root / entry["testPath"]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise RuntimeError(f"등록 테스트 경로를 확인하세요: {entry['testPath']}")
        nodes = entry.get("testNodes", [""])
        if entry["testPath"].endswith("hardware_data/test_mysql.py") and nodes != [MYSQL_READ]:
            raise ValueError("mysql 모듈은 원본 호환 근거 SELECT 검사 1건만 허용합니다.")
        for node in nodes:
            if node and not all(part.isidentifier() for part in node.split("::")):
                raise ValueError(f"허용하지 않는 pytest 대상: {node}")
            targets.append(str(path) + ("::" + node if node else ""))
    return list(dict.fromkeys(targets))


def unfreeze_report(path: Path) -> None:
    """사용자 문서 규칙에 따라 모듈 Excel의 행 고정을 사용하지 않습니다."""
    with ZipFile(path) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    for name, data in list(entries.items()):
        if name.startswith("xl/worksheets/") and name.endswith(".xml"):
            document = ET.fromstring(data.decode("utf-8"))
            for view in document.findall(".//{*}sheetView"):
                for child in list(view):
                    if child.tag.endswith("}pane"):
                        view.remove(child)
            entries[name] = ET.tostring(document, encoding="utf-8", xml_declaration=True)
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--test-id", action="append", help="catalog.json의 모듈 ID, 여러 번 선택 가능"
    )
    parser.add_argument("--with-db", action="store_true", help="설정된 실제 DB의 SELECT 검사 포함")
    parser.add_argument(
        "--full-db", action="store_true", help="지원 중단: DB 쓰기·재적재 검사는 실행하지 않음"
    )
    parser.add_argument("--report-dir", type=Path, help="XML·Excel·실행 명세를 모을 상위 폴더")
    parser.add_argument(
        "--model-cache", type=Path, help="이미 준비된 RAG 모델 캐시. 서비스 설정은 바꾸지 않음"
    )
    args = parser.parse_args()
    if args.full_db:
        parser.error("--full-db 쓰기 검사는 제외했습니다. 실제 DB 조회에는 --with-db를 사용하세요.")
    root = Path(PROJECT_PATH).expanduser().resolve()
    validate_project_layout(root, TEST_ROOT)
    python = get_test_python()
    if not python.is_file():
        raise RuntimeError("설정된 프로젝트 Python 실행기가 없습니다.")
    if Path(sys.executable).resolve() != python:
        return subprocess.run(
            [str(python), "-B", str(__file__), *sys.argv[1:]], check=False
        ).returncode
    validate_python_runtime()
    catalog = json.loads((MODULE_ROOT / "catalog.json").read_text(encoding="utf-8"))
    definitions = catalog["tests"]
    if args.test_id:
        unknown = set(args.test_id) - {entry["id"] for entry in definitions}
        if unknown:
            raise ValueError("미등록 모듈: " + ", ".join(sorted(unknown)))
        definitions = [entry for entry in definitions if entry["id"] in args.test_id]
    targets = build_targets(root, definitions)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    reports = (args.report_dir or TEST_ROOT / "reports").resolve() / (stamp + "_module")
    reports.mkdir(parents=True, exist_ok=False)
    identity = new_report_identity(
        test_type="module",
        branch_name=get_repository_branch_name(root),
        requirement_id="ALL",
        subject="value-flow-suite",
        sequence="001",
    )
    report = reports / identity.file_name
    env = os.environ.copy()
    env.update(
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONIOENCODING="utf-8",
        PYTHONPATH=os.pathsep.join([str(root / "backend"), str(MODULE_ROOT)]),
        TEST_PROJECT_PATH=str(root),
        RUN_MYSQL_TESTS="1" if args.with_db else "0",
    )
    if args.model_cache:
        env["BUILDWISE_RAG_MODEL_CACHE"] = str(args.model_cache.resolve())
    command = [
        str(python),
        "-B",
        "-m",
        "pytest",
        *targets,
        "-q",
        "-p",
        "no:cacheprovider",
        "-p",
        "tests.common.assertion_details",
        "-o",
        "pythonpath=.",
        "-o",
        "enable_assertion_pass_hook=true",
        "-o",
        "junit_family=xunit2",
        "-o",
        f"junit_suite_name={identity.suite_title}",
        f"--basetemp={reports / 'tmp'}",
        f"--junitxml={report}",
        f"--junit-prefix={identity.junit_prefix}",
    ]
    manifest = {
        "started": stamp,
        "project": str(root),
        "python": str(python),
        "modules": definitions,
        "targets": targets,
        "database": "SELECT only" if args.with_db else "선행 조건 미선택: DB 검사는 Blocked",
        "excluded": catalog.get("excluded", []),
        "report": str(report),
    }
    for entry in definitions:
        print(f"[모듈] {entry['id']}: {entry['label']} / {entry.get('mode', '')}", flush=True)
    print(
        "DB 테스트 행 생성·수정·재적재 제외. 실패 이후에도 나머지 pytest 검사를 계속합니다.",
        flush=True,
    )
    result = subprocess.run(command, cwd=root, env=env, check=False).returncode
    manifest["exit_code"] = result
    try:
        enrich_report(report)
        print_connections(report)
        cases = list(ET.parse(report).getroot().iter("testcase"))
        manifest["counts"] = dict(
            Counter(
                "Blocked"
                if c.find("skipped") is not None
                else "Fail"
                if c.find("failure") is not None or c.find("error") is not None
                else "Pass"
                for c in cases
            )
        )
        manifest["testcases"] = [
            {
                "name": c.get("name"),
                "class": c.get("classname"),
                "seconds": c.get("time"),
                "reason": next(
                    (
                        c.find(tag).get("message", "")
                        for tag in ["failure", "error", "skipped"]
                        if c.find(tag) is not None
                    ),
                    "",
                ),
            }
            for c in cases
        ]
        excel = export_junit_excel(report)
        unfreeze_report(Path(excel))
        print("결과: " + json.dumps(manifest["counts"], ensure_ascii=False))
        print(f"XML: {report}\nEXCEL: {excel}")
    except (OSError, ValueError, RuntimeError, ET.ParseError) as error:
        manifest["report_error"] = str(error)
        result = result or 2
    finally:
        (reports / "execution.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return result


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(2) from error
