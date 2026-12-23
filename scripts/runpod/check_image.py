"""Run inside the built image with --network none. No generation or SDK startup."""

import json
import os
import subprocess
import sys
from http.client import HTTPConnection
from pathlib import Path

import worker


def check_reply(runtime, serving):
    """CPU에서 실제 두 LoRA를 장착하고 전환한다. 기본 모델 행렬은 메모리에 올리지 않는다."""
    import torch
    from peft import PeftModel, get_peft_model_state_dict
    from safetensors.torch import load_file
    from transformers import AutoConfig, AutoModelForCausalLM

    if os.getenv("BUILDWISE_PC_REPLY_RUN") != serving.REPLY_V12:
        raise ValueError("V12 이미지 설정 누락")
    serving.verify_reply(serving.REPLY_DIR, runtime.MODEL, runtime.REV)
    config = AutoConfig.from_pretrained(runtime.BASE, local_files_only=True)
    with torch.device("meta"):
        base = AutoModelForCausalLM.from_config(config)
    # 실제 크기와 이름은 유지하고, 어댑터가 붙는 선형층의 기본 출력만 0으로 둔다.
    for layer in base.model.layers:
        for projection in (layer.self_attn.q_proj, layer.self_attn.v_proj):
            projection.weight = torch.nn.Parameter(
                torch.zeros(1).expand(projection.weight.shape), requires_grad=False
            )
    model = PeftModel.from_pretrained(base, "/app/pc-v5/adapter", is_trainable=False)
    model.load_adapter(
        str(serving.REPLY_DIR), adapter_name="reply_v12", is_trainable=False
    )
    model.set_adapter("default")
    model.eval()
    projection = base.model.layers[0].self_attn.q_proj
    sample = torch.ones(1, config.hidden_size)
    with torch.no_grad():
        intent = projection(sample)
        with serving.reply_adapter(model):
            actual = get_peft_model_state_dict(
                model, adapter_name="reply_v12", save_embedding_layers=False
            )
            saved = load_file(serving.REPLY_DIR / "adapter_model.safetensors")
            if actual.keys() != saved.keys() or any(
                not torch.equal(actual[k], saved[k]) for k in saved
            ):
                raise ValueError("V12 파라미터 장착 오류")
            answer = projection(sample)
            if not torch.count_nonzero(answer) or not torch.count_nonzero(intent):
                raise ValueError("활성 어댑터 출력 누락")
            with torch.inference_mode(), model.disable_adapter():
                if torch.count_nonzero(projection(sample)):
                    raise ValueError("구조화 출력의 어댑터 분리 실패")
            if not torch.equal(answer, projection(sample)):
                raise ValueError("V12 재활성화 실패")
        if not torch.equal(intent, projection(sample)) or torch.equal(intent, answer):
            raise ValueError("V5 복귀 실패")
    print(f"PASS · V12 {len(saved)} tensors · V5 → V12 → base → V12 → V5", flush=True)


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
    if "--require-v12" in sys.argv or os.getenv("BUILDWISE_PC_REPLY_RUN"):
        check_reply(runtime, serve_intent)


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
