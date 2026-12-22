"""One sequential Runpod queue worker, two loopback-only model processes."""

import json
import os
import socket
import subprocess
import sys
import time
from http.client import HTTPConnection, HTTPException
from threading import Lock

NVIDIA = "/opt/conda/lib/python3.11/site-packages/nvidia"
LLAMA = [
    "/opt/llama-libs/ld-linux-x86-64.so.2",
    "--library-path",
    f"/opt/llama-libs:/app/llama-b13065:{NVIDIA}/cublas/lib:{NVIDIA}/cuda_runtime/lib:/opt/conda/lib:/usr/local/nvidia/lib64",
    "/app/llama-b13065/llama-server",
]
PC = [sys.executable, "-B", "scripts/rag_ml/pc_intent/runpod_worker.py", "serve"]
QWEN = [
    *LLAMA,
    "-m",
    "/app/qwen.gguf",
    "--alias",
    "Qwen3.5-9B",
    "--host",
    "127.0.0.1",
    "--port",
    "18761",
    "--ctx-size",
    "8192",
    "--parallel",
    "1",
    "--n-gpu-layers",
    "all",
    "--device",
    "CUDA0",
    "--fit",
    "off",
    "--reasoning",
    "off",
    "--cache-ram",
    "0",
    "--cors-origins",
    "localhost",
    "--no-ui",
    "--no-slots",
    "--no-context-shift",
]
MODELS = {
    "pc": (PC, 18762, "/generate", 131072),
    "interior": (QWEN, 18761, "/v1/chat/completions", 65536),
}
processes = {}
lock = Lock()


def ready(target, *, timeout=55):
    command, port, _, _ = MODELS[target]
    proc = processes.get(target)
    if proc is not None and proc.poll() is None:
        return
    env = {k: v for k, v in os.environ.items() if not k.startswith("RUNPOD_")}
    # The alternate loader changes /proc/self/exe. Search the binary directory for GGML backends.
    proc = subprocess.Popen(
        command,
        cwd="/app/llama-b13065" if target == "interior" else "/app",
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    processes[target] = proc
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and proc.poll() is None:
        try:
            if target == "pc":
                with socket.create_connection(("127.0.0.1", port), timeout=1):
                    return
            else:
                conn = HTTPConnection("127.0.0.1", port, timeout=1)
                try:
                    conn.request("GET", "/health")
                    if conn.getresponse().status == 200:
                        return
                finally:
                    conn.close()
        except (OSError, HTTPException):
            pass
        time.sleep(0.25)
    if proc.poll() is None:
        proc.kill()
        proc.wait()
    raise RuntimeError("model startup failed")


def handler(job):
    try:
        request = job["input"]
        target, payload = request["target"], request["payload"]
        _, port, path, limit = MODELS[target]
        if not isinstance(payload, dict):
            raise TypeError
        if target == "interior":
            if payload.get("model") != "Qwen3.5-9B" or payload.get(
                "max_tokens"
            ) not in (64, 512):
                raise ValueError
        elif payload.get("task", "plan") not in ("plan", "structured", "identity"):
            raise ValueError
        body = json.dumps(payload, ensure_ascii=False).encode()
        if len(body) > 512_000:
            raise ValueError
        with lock:
            ready(target)
            conn = HTTPConnection("127.0.0.1", port, timeout=120)
            try:
                conn.request("POST", path, body, {"Content-Type": "application/json"})
                response = conn.getresponse()
                data = response.read(limit + 1)
                if response.status != 200 or not 0 < len(data) <= limit:
                    raise ValueError
                return {"target": target, "body": data.decode()}
            finally:
                conn.close()
    except (KeyError, TypeError, ValueError, OSError, HTTPException, RuntimeError):
        # Do not include prompts, source documents or raw model errors in job logs.
        return {"error": "Inference unavailable"}


if __name__ == "__main__":
    import runpod

    runpod.serverless.start({"handler": handler})
