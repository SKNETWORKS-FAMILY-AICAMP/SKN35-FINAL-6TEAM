# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Run PC intent training with 'uv run train_pc.py' or just verify data with 'check'."""

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

VAR = Path(__file__).resolve().parent / "var"
PYTHON = VAR / "buildwise-interior/llama-sft/.venv/Scripts/python.exe"
RUNNER = VAR / "buildwise-pc/intent-v1/run.py"


def progress(line):
    if not line.startswith('{"step":'):
        return line
    m = json.loads(line)
    step, total = m["step"], m["total"]
    bar = ("#" * (20 * step // total)).ljust(20, "-")
    eta = "계산 중"
    if step == total:
        eta = "0분"
    elif step >= 50 and m["eta_seconds"] is not None:
        eta = f"{math.ceil(m['eta_seconds'] / 60)}분"
    status = (
        f"[{bar}] {step / total:5.1%} | {step}/{total} | "
        f"남은 학습 {eta} | loss {m['loss']:.3f}"
    )
    if step == total:
        status += "\n학습 스텝 종료. 어댑터 저장과 자동 검증을 기다립니다."
    return status


def main():
    parser = argparse.ArgumentParser(
        prog="uv run train_pc.py",
        description="기본 실행은 PC 의도 학습과 자동 검증입니다.",
    )
    parser.add_argument(
        "mode",
        nargs="?",
        default="train",
        choices=["check", "train", "resume", "validation", "test"],
    )
    parser.add_argument("--run", default="pc-v1", help="결과 폴더 이름 (기본 pc-v1)")
    args = parser.parse_args()
    for path in (PYTHON, RUNNER):
        if not path.is_file():
            sys.exit(f"필수 파일을 찾을 수 없습니다. {path}")

    cmd = [str(PYTHON), "-B", "-X", "utf8", "-u", str(RUNNER)]
    cmd.extend([args.mode, "--run", args.run])
    print(f"PC 의도 모델 | {args.run} | {args.mode} | 데이터 검사 중", flush=True)
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, encoding="utf-8") as process:
        for line in process.stdout:
            print(progress(line.rstrip("\r\n")), flush=True)
        code = process.wait()

    if code:
        return code
    if args.mode == "check":
        print("데이터 검사 통과. 학습은 실행하지 않았습니다.")
    elif args.mode in ("train", "resume", "validation"):
        report = RUNNER.parent / "runs" / args.run / "validation-metrics.json"
        if not report.is_file():
            sys.exit(f"검증 결과 파일이 없습니다. {report}")
        print(f"검증 완료 | {report}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
