"""RAG 평가 진입점. 테스트 폴더에서 직접 실행한다."""

import runpy
from pathlib import Path

if __name__ == "__main__":
    runpy.run_path(
        str(Path(__file__).resolve().parent / "rag_agent" / "evaluation" / "run.py"),
        run_name="__main__",
    )
