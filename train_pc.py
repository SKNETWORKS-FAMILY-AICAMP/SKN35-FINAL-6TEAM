# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Launch the PC trainer from the repository root with the local CUDA interpreter."""

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHON = ROOT / "var/buildwise-interior/llama-sft/.venv/Scripts/python.exe"
RUNNER = ROOT / "scripts/rag_ml/pc_intent/run.py"
MODES = ("check", "train", "resume", "validation", "test")


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="uv run --project . train_pc.py",
        description="선택한 PC 의도 데이터로 학습한 뒤 자동 검증합니다.",
    )
    parser.add_argument(
        "version", nargs="?", type=str.lower, choices=("v1", "v2", "v3", "v4", "v5"), default="v1"
    )
    parser.add_argument("mode", nargs="?", default="train", choices=MODES)
    parser.add_argument("--run", help="버전별 runs 아래의 실행 이름")
    argv = sys.argv[1:] if argv is None else argv
    # Keep existing commands such as 'train_pc.py check' on V1.
    if argv and argv[0] in MODES:
        argv = ["v1", *argv]
    args = parser.parse_args(argv)
    for path in (PYTHON, RUNNER):
        if not path.is_file():
            sys.exit(f"필수 파일을 찾을 수 없습니다. {path}")

    cmd = [str(PYTHON), "-B", "-X", "utf8", "-u", str(RUNNER)]
    cmd.extend([args.mode, "--dataset", args.version, "--progress"])
    if args.run is not None:
        cmd.extend(["--run", args.run])
    return subprocess.run(cmd, check=False).returncode


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
