"""실제 DB SELECT 검사를 포함해 등록된 모듈 전체를 실행합니다."""

import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

if __name__ == "__main__":
    runner = Path(__file__).resolve().with_name("run.py")
    raise SystemExit(
        subprocess.run(
            [sys.executable, "-B", str(runner), "--with-db", *sys.argv[1:]], check=False
        ).returncode
    )
