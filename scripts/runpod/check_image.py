"""Run inside the built image with --network none. No generation or SDK startup."""

import json
import subprocess
import sys
from http.client import HTTPConnection
from pathlib import Path

import worker


def check_pc():
    root = Path("/app")
    scripts = root / "scripts/rag_ml"
    sys.path[:0] = [str(scripts / "pc_intent"), str(scripts / "interior_sft")]
    import runpod_worker
    import runtime
    import serve_intent

    runtime.BASE = runpod_worker.STORE / "base" / runtime.REV
    runpod_worker.verify_files(root, runtime.BASE, runtime.MODEL, runtime.REV)
    tokenizer = runtime.load_tokenizer()
    if not tokenizer.encode("게임용 PC 본체") or "v5" not in serve_intent.DATASETS:
        raise ValueError("PC V5 토크나이저 또는 실행기 오류")
    print("PASS · V5 adapter, Llama base, Korean tokenizer", flush=True)


def check_qwen():
    subprocess.run([*worker.LLAMA, "--version"], check=True)
    # Read the GGUF header and tokenize through the packaged HTTP server on this CPU.
    command = [
        *worker.QWEN,
        "--no-warmup",
        "--no-repack",
        "--threads",
        "1",
        "--load-mode",
        "mmap",
        "--numa",
        "distribute",
        "--batch-size",
        "32",
    ]
    for option, value in (
        ("--device", "none"),
        ("--n-gpu-layers", "0"),
        ("--ctx-size", "1024"),
    ):
        command[command.index(option) + 1] = value
    _, port, path, limit = worker.MODELS["interior"]
    worker.MODELS["interior"] = command, port, path, limit
    try:
        worker.ready("interior", timeout=600)
        conn = HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request("GET", "/v1/models")
            if json.load(conn.getresponse())["data"][0]["id"] != "Qwen3.5-9B":
                raise ValueError("Qwen 모델명 오류")
            body = json.dumps({"content": "책상과 침대"}).encode()
            conn.request(
                "POST", "/tokenize", body, {"Content-Type": "application/json"}
            )
            if not json.load(conn.getresponse())["tokens"]:
                raise ValueError("Qwen 토크나이저 오류")
        finally:
            conn.close()
        print("PASS · Qwen3.5-9B GGUF, Korean tokenizer", flush=True)
    finally:
        proc = worker.processes.get("interior")
        if proc and proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=15)


if __name__ == "__main__":
    check_pc()
    check_qwen()
