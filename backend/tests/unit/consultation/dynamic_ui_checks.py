"""Run the isolated React UI suite once, then report each Node test separately in ALL."""

import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tests.common.assertion_details import append_check

SCRIPT = Path(__file__).with_name("dynamic_ui.test.mjs")
ROOT = SCRIPT.resolve().parents[4]
CASES = {
    "UT-MD-13-01": "신규 PC 선택 시 설문 창 표시",
    "UT-MD-13-02": "설문 제출 시 확인 화면 표시",
    "UT-MD-13-03": "입력 내용 고치기 선택 시 설문으로 복귀",
    "UT-MD-13-04": "설문을 접으면 채팅 입력 가능",
    "UT-MD-13-05": "설문 재개 시 작성 중인 예산 유지",
    "UT-MD-13-06": "채팅 요청에 설문 조건 포함",
    "UT-MD-13-07": "설계 요청의 추가 질문을 확인 창에 표시",
}


@pytest.fixture(scope="module")
def ui_results(tmp_path_factory):
    node = shutil.which("node")
    if not node:
        pytest.fail("PC 상담 UI 검사에 필요한 Node.js를 찾을 수 없습니다.")
    report = tmp_path_factory.mktemp("consult-ui") / "node.xml"
    result = subprocess.run(
        [
            node,
            "--test",
            "--test-reporter=junit",
            f"--test-reporter-destination={report}",
            str(SCRIPT),
        ],
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=150,
        check=False,
    )
    try:
        suite = ET.parse(report)
    except (OSError, ET.ParseError) as exc:
        pytest.fail(f"Node JUnit 결과를 읽을 수 없습니다. {exc} {result.stderr[-800:]}")
    cases = {}
    for row in suite.iter("testcase"):
        key = row.get("name", "").partition(" ")[0]
        if key not in CASES or key in cases:
            pytest.fail(
                f"예상하지 못한 UI 결과 또는 중복 ID: {key} {''.join(row.itertext())[:500]}"
            )
        cases[key] = row
    if result.returncode and not any(
        row.find("failure") is not None or row.find("error") is not None for row in cases.values()
    ):
        pytest.fail(f"Node 실행 오류({result.returncode}): {result.stderr[-800:]}")
    return cases


@pytest.mark.parametrize("case_id", CASES)
def test_pc_dynamic_ui(case_id, ui_results):
    row = ui_results.get(case_id)
    if row is None:
        pytest.fail(f"{case_id} 결과 누락")
    name = row.get("name")
    if name != f"{case_id} {CASES[case_id]}":
        pytest.fail(f"UI 케이스명 불일치: {name}")
    if row.find("skipped") is not None:
        pytest.skip(f"{name} 실행되지 않음")
    problem = next((n for n in row if n.tag in {"failure", "error"}), None)
    passed = problem is None
    detail = (
        "통과" if passed else " ".join([problem.get("message", ""), *problem.itertext()])[:1600]
    )
    append_check(
        name, CASES[case_id], detail, passed, f"Playwright · 로컬 UI · {row.get('time')}초"
    )
    if not passed:
        pytest.fail(detail, pytrace=False)
