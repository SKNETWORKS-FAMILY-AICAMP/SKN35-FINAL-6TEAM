"""Shared offline tokenizer and CUDA-only NF4 model for training and serving."""

import json
import os
from pathlib import Path

for key in (
    "HF_HUB_OFFLINE",
    "HF_HUB_DISABLE_TELEMETRY",
    "TRANSFORMERS_OFFLINE",
    "DO_NOT_TRACK",
):
    os.environ[key] = "1"
os.environ["WANDB_MODE"] = "disabled"
os.environ["TOKENIZERS_PARALLELISM"] = "false"

import torch  # noqa: E402 - set offline mode before loading model libraries
from transformers import AutoModelForCausalLM, AutoTokenizer, StaticCache  # noqa: E402

ROOT = Path(__file__).resolve().parents[3] / "var/buildwise-interior/llama-sft"
MODEL = "unsloth/Meta-Llama-3.1-8B-Instruct-bnb-4bit"
REV = "f15c379fb32bb402fa06a7ae9aecb1febf4b79ec"
BASE = ROOT / "base" / REV
SYSTEM = (
    "가구 상담원입니다. 고객이 말한 방 크기, 예산, 보유 가구와 최신 정정을 기억하고 "
    "질문에 짧고 자연스러운 한국어로 답하세요. 확인되지 않은 가격이나 배치 가능 여부는 "
    "단정하지 말고 필요한 정보만 물으세요. 답변에 문서 목록이나 링크를 쓰지 마세요."
)


def load_tokenizer():
    return AutoTokenizer.from_pretrained(BASE, local_files_only=True)


def load_model():
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError("CUDA bf16 is required")
    model = AutoModelForCausalLM.from_pretrained(
        BASE,
        torch_dtype=torch.bfloat16,
        device_map={"": 0},
        local_files_only=True,
        attn_implementation="sdpa",
    )
    if not model.is_loaded_in_4bit or any(p.device.type != "cuda" for p in model.parameters()):
        raise RuntimeError("Expected the entire NF4 model on CUDA")
    return model


def messages(history, question, evidence=None):
    context = ""
    if evidence:
        context = "\n서버 참고자료 (관련 있는 사실만 사용): " + json.dumps(
            evidence, ensure_ascii=False, separators=(",", ":")
        )
    return [
        dict(role="system", content=SYSTEM + context),
        *history,
        dict(role="user", content=question),
    ]


def encode_prompt(tokenizer, conversation):
    return tokenizer.apply_chat_template(conversation, tokenize=True, add_generation_prompt=True)


@torch.inference_mode()
def prefill(model, ids, extra=0):
    length = ids.shape[1]
    if length > 8192:
        raise ValueError("Input exceeds the local inference limit")
    cache = StaticCache(
        config=model.config,
        max_batch_size=1,
        max_cache_len=length + extra,
        device=ids.device,
        dtype=torch.bfloat16,
    )
    positions = torch.arange(length + extra, device=ids.device)
    for start in range(0, length, 128):
        stop = min(start + 128, length)
        output = model(
            input_ids=ids[:, start:stop],
            past_key_values=cache,
            cache_position=positions[start:stop],
            use_cache=True,
            logits_to_keep=1,
        )
    return output.logits[0, -1], cache, positions


@torch.inference_mode()
def generate(model, tokenizer, conversation, *, max_new_tokens=120):
    ids = torch.tensor([encode_prompt(tokenizer, conversation)], device="cuda")
    logits, cache, positions = prefill(model, ids, max_new_tokens)
    stops = model.generation_config.eos_token_id
    stops = {stops} if isinstance(stops, int) else set(stops)
    output = []
    for offset in range(max_new_tokens):
        token = logits.argmax().reshape(1, 1)
        value = token.item()
        if value in stops:
            break
        output.append(value)
        if offset + 1 < max_new_tokens:
            start = ids.shape[1] + offset
            logits = model(
                input_ids=token,
                past_key_values=cache,
                cache_position=positions[start : start + 1],
                use_cache=True,
                logits_to_keep=1,
            ).logits[0, -1]
    return tokenizer.decode(output, skip_special_tokens=True).strip()
