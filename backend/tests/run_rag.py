"""12월 21일 기준 RAG 검색·예외 평가. 배포 상담은 --deployed로 실행한다."""

import runpy
from pathlib import Path

if __name__ == "__main__":
    runpy.run_path(
        str(Path(__file__).resolve().parent / "rag_agent" / "evaluation" / "run.py"),
        run_name="__main__",
    )
