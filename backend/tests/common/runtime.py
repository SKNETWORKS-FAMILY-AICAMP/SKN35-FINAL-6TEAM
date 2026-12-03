"""네 가지 테스트 단계가 공유하는 Python 실행 기준."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REQUIRED_PYTHON = (3, 14)


def launch_unit_tests(*arguments: str) -> int:
    """설정된 프로젝트 Python으로 단위 테스트 실행기를 호출합니다."""
    python = get_test_python()
    if not python.is_file():
        raise RuntimeError(f"tests/config.py의 PROJECT_PYTHON 실행기를 찾을 수 없습니다: {python}")
    version = subprocess.run(
        [str(python), "-B", "-c", "import sys; print('.'.join(map(str, sys.version_info[:2])))"],
        capture_output=True,
        text=True,
        check=False,
    )
    expected = ".".join(map(str, REQUIRED_PYTHON))
    if version.returncode != 0 or version.stdout.strip() != expected:
        raise RuntimeError(f"PROJECT_PYTHON은 프로젝트 환경 Python {expected}여야 합니다: {python}")

    runner = Path(__file__).resolve().parents[1] / "unit" / "run.py"
    print(f"프로젝트 Python: {python}", flush=True)
    return subprocess.run([str(python), "-B", str(runner), *arguments], check=False).returncode


def validate_python_runtime() -> None:
    """Python 3.14가 아니면 테스트 산출물을 만들기 전에 중단합니다."""
    current = sys.version_info[:2]
    if current != REQUIRED_PYTHON:
        expected = ".".join(map(str, REQUIRED_PYTHON))
        actual = ".".join(map(str, current))
        raise RuntimeError(
            f"테스트 도구는 Python {expected}가 필요합니다. "
            f"현재 실행기는 Python {actual}입니다: {sys.executable}"
        )


def validate_project_layout(project: Path, test_root: Path) -> None:
    """실행 대상과 이 테스트 실행기가 같은 체크아웃인지 확인합니다."""
    project, test_root = project.resolve(), test_root.resolve()
    if test_root != project / "backend" / "tests":
        raise RuntimeError("PROJECT_PATH와 실행 중인 backend/tests의 체크아웃이 다릅니다.")
    for relative in ["backend/pyproject.toml", "frontend/package.json"]:
        if not (project / relative).is_file():
            raise RuntimeError(f"프로젝트 필수 경로를 찾을 수 없습니다: {relative}")


def get_test_python() -> Path:
    """명시된 설정을 우선하고 기본 설정일 때 프로젝트 venv를 사용합니다."""
    import os

    from config import PROJECT_PATH, PROJECT_PYTHON

    configured = Path(PROJECT_PYTHON).expanduser().resolve()
    root = Path(PROJECT_PATH).expanduser().resolve()
    local = root / "backend" / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if (
        not os.getenv("BUILDWISE_TEST_PYTHON")
        and configured == Path(sys.executable).resolve()
        and local.is_file()
    ):
        return local.resolve()
    return configured


def pytest_node_from_command(command: str) -> str | None:
    """명령을 실행하지 않고 직접 pytest/pytest.main 목록의 nodeid만 읽습니다."""
    import re

    match = re.search(r"['\"](backend/tests/[^'\"\n]+::[^'\"\n]+)['\"]", command)
    return match[1] if match else None
