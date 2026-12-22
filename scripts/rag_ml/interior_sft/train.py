"""One shuffled epoch, one complete conversation target per CUDA optimizer step."""

import argparse
import hashlib
import json
import math
import random
import time
from datetime import UTC, datetime

from peft import LoraConfig, get_peft_model
from runtime import (
    MODEL,
    REV,
    ROOT,
    SYSTEM,
    encode_prompt,
    load_model,
    load_tokenizer,
    messages,
    torch,
)

LIMIT = 1024
SEED = 20261208
WARMUP = 10
LR = 8e-5


def write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf8")
    tmp.replace(path)


def dataset(tok, data_dir=ROOT, *, consultation=False, max_length=LIMIT):
    samples, sizes, omit, used, rare = [], [], [], [], []
    targets = 0
    for line in (data_dir / "train.jsonl").open(encoding="utf8"):
        r = json.loads(line)
        if consultation:
            from serve import consultation_messages

            context = consultation_messages(r)
        else:
            context = messages(r["history"], r["question"])
        prefix = encode_prompt(tok, context)
        ids = tok.apply_chat_template(
            [*context, dict(role="assistant", content=r["answer"])], tokenize=True
        )
        assert (
            ids[: len(prefix)] == prefix
            and ids[-1] == tok.eos_token_id
            and len(ids) - len(prefix) >= 2
        )
        sizes.append(len(ids))
        if len(ids) > max_length:
            omit.append(dict(id=r["id"], tokens=len(ids), reason="full_example_over_limit"))
            continue
        used.append(r["id"])
        if r["room_budget"]:
            rare.append(dict(group=r["group"], tokens=len(ids), history=len(r["history"])))
        targets += len(ids) - len(prefix)
        samples.append((ids, len(prefix)))
    sizes.sort()
    write_json(
        data_dir / "token_audit.json",
        dict(
            max_length=max_length,
            quantiles={
                str(p): sizes[round((len(sizes) - 1) * p / 100)] for p in [0, 50, 90, 95, 99, 100]
            },
            trained_candidate_ids=used,
            excluded=omit,
            truncated_targets=0,
            truncated_history=0,
            room_budget=rare,
            total_input_tokens=sum(len(s[0]) for s in samples),
            total_target_tokens=targets,
        ),
    )
    random.Random(SEED).shuffle(samples)
    return samples


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        required=True,
        help="A fresh run directory or a checkpoint to resume",
    )
    parser.add_argument("--resume", action="store_true")
    parser.add_argument(
        "--intent-data", help="Prepared request-resolution data under the local SFT directory"
    )
    parser.add_argument("--lr", type=float, default=LR)
    parser.add_argument("--max-length", type=int, default=LIMIT)
    args = parser.parse_args()
    out = ROOT / args.output
    out.mkdir(parents=True, exist_ok=args.resume)
    torch.manual_seed(SEED)
    torch.cuda.manual_seed_all(SEED)
    tok = load_tokenizer()
    data_dir = ROOT / args.intent_data if args.intent_data else ROOT
    if args.intent_data:
        files = [
            "train.jsonl",
            "token_audit.json",
            "heldout.jsonl",
            "criteria.jsonl",
            "external_holdout.json",
            "selection.json",
            "screening.json",
        ]
    else:
        files = ["train.jsonl", "validation.jsonl", "heldout.jsonl", "token_audit.json"]
    samples = dataset(
        tok, data_dir, consultation=bool(args.intent_data), max_length=args.max_length
    )
    if not samples:
        raise ValueError("No complete training examples")
    fingerprint = [
        dict(file=p, sha256=hashlib.sha256((data_dir / p).read_bytes()).hexdigest()) for p in files
    ]
    fit(
        out,
        tok,
        samples,
        fingerprint,
        max_length=args.max_length,
        lr=args.lr,
        resume=args.resume,
        system=SYSTEM,
        intent_data=args.intent_data,
    )


def fit(
    out,
    tok,
    samples,
    fingerprint,
    *,
    max_length,
    lr,
    resume,
    system,
    intent_data=None,
    on_progress=None,
    rank=8,
):
    """Train an independent adapter from already tokenized (ids, prompt length) pairs."""
    if type(rank) is not int or rank <= 0 or not math.isfinite(lr) or lr <= 0:
        raise ValueError("LoRA 랭크와 학습률은 양수여야 합니다.")
    cfg = dict(
        base_model="meta-llama/Llama-3.1-8B-Instruct",
        quantized_model=MODEL,
        revision=REV,
        quantization="bitsandbytes NF4 double quantization",
        compute_dtype="bfloat16",
        max_length=max_length,
        epoch=1,
        batch_size=1,
        gradient_accumulation_steps=1,
        checkpointing=True,
        seed=SEED,
        warmup=WARMUP,
        lr=lr,
        optimizer="AdamW",
        lr_schedule="warmup_cosine",
        r=rank,
        alpha=2 * rank,
        dropout=0.0,
        modules=["q_proj", "v_proj"],
        objective="assistant answer plus end-of-turn only",
        system=system,
        train_rows=len(samples),
        input_sha256=fingerprint,
        torch=torch.__version__,
        cuda=torch.version.cuda,
        device=torch.cuda.get_device_name(),
    )
    if intent_data:
        cfg["intent_data"] = intent_data
        cfg["prompt_format"] = "serve.consultation_messages; no intent or rubric in model input"
    if resume:
        assert cfg == json.loads((out / "run.json").read_text("utf8"))
    else:
        write_json(out / "run.json", cfg)
    model = load_model()
    model.requires_grad_(False)
    model.config.use_cache = False
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model = get_peft_model(
        model,
        LoraConfig(
            r=cfg["r"],
            lora_alpha=cfg["alpha"],
            lora_dropout=cfg["dropout"],
            target_modules=cfg["modules"],
            task_type="CAUSAL_LM",
        ),
    )
    model.train()
    trainable = {n: p for n, p in model.named_parameters() if p.requires_grad}
    assert trainable and all("lora_" in n and p.device.type == "cuda" for n, p in trainable.items())
    opt = torch.optim.AdamW(trainable.values(), lr=lr, weight_decay=0.01)
    checkpoint = out / "resume.pt"
    start, total_tokens, total_targets, carried_time, previous_peak = 0, 0, 0, 0.0, 0
    if resume:
        state = torch.load(checkpoint, map_location="cpu", weights_only=True)
        start, total_tokens, total_targets, carried_time, previous_peak = state["stats"]
        with torch.no_grad():
            for name, p in trainable.items():
                p.copy_(state["weights"][name])
        opt.load_state_dict(state["optimizer"])
        del state
    torch.cuda.synchronize()
    torch.cuda.reset_peak_memory_stats()
    started = time.monotonic()
    warm_time, warm_total, warm_targets = started, total_tokens, total_targets
    total_expected = sum(len(ids) for ids, _ in samples)
    for i in range(start, len(samples)):
        step = i + 1
        ids, prefix = samples[i]
        tokens = torch.tensor([ids], device="cuda")
        n = len(ids) - prefix
        scale = (
            step / WARMUP
            if step <= WARMUP
            else (1 + math.cos(math.pi * (step - WARMUP) / (len(samples) - WARMUP))) / 2
        )
        opt.param_groups[0]["lr"] = lr * scale
        # The frozen LM head only needs the hidden states predicting target tokens.
        logits = model(input_ids=tokens[:, :-1], use_cache=False, logits_to_keep=n).logits[0]
        loss = torch.nn.functional.cross_entropy(logits.float(), tokens[0, prefix:])
        loss.backward()
        norm = torch.nn.utils.clip_grad_norm_(trainable.values(), 1.0, error_if_nonfinite=True)
        opt.step()
        opt.zero_grad(set_to_none=True)
        total_tokens += len(ids)
        total_targets += n
        if step == WARMUP:
            torch.cuda.synchronize()
            warm_time, warm_total, warm_targets = (
                time.monotonic(),
                total_tokens,
                total_targets,
            )
        log_step = step in (1, WARMUP, 50) or step % 100 == 0 or step == len(samples)
        if log_step or on_progress is not None:
            torch.cuda.synchronize()
            now = time.monotonic()
            elapsed = carried_time + now - started
            rate = (total_tokens - warm_total) / max(0.001, now - warm_time)
            peak = max(previous_peak, torch.cuda.max_memory_allocated())
            metrics = dict(
                step=step,
                total=len(samples),
                tokens=total_tokens,
                targets=total_targets,
                train_seconds=elapsed,
                postwarmup_tokens_per_second=rate,
                postwarmup_target_tokens_per_second=(total_targets - warm_targets)
                / max(0.001, now - warm_time),
                eta_seconds=(total_expected - total_tokens) / rate if rate else None,
                peak_allocated_MiB=round(peak / 2**20, 1),
                peak_reserved_MiB=round(torch.cuda.max_memory_reserved() / 2**20, 1),
                loss=loss.item(),
                grad_norm=norm.item(),
                utc=datetime.now(UTC).isoformat(),
            )
            if on_progress is not None:
                on_progress(metrics)
            else:
                print(json.dumps(metrics), flush=True)
            if log_step:
                with (out / "metrics.jsonl").open("a", encoding="utf8") as f:
                    print(json.dumps(metrics), file=f)
        if step == 50 or step % 250 == 0:
            tmp = checkpoint.with_suffix(".tmp")
            torch.save(
                dict(
                    stats=(
                        step,
                        total_tokens,
                        total_targets,
                        carried_time + time.monotonic() - started,
                        max(previous_peak, torch.cuda.max_memory_allocated()),
                    ),
                    weights={k: v.detach().cpu() for k, v in trainable.items()},
                    optimizer=opt.state_dict(),
                ),
                tmp,
            )
            tmp.replace(checkpoint)
    adapter = out / "adapter"
    model.peft_config["default"].base_model_name_or_path = MODEL
    model.peft_config["default"].revision = REV
    model.save_pretrained(adapter, safe_serialization=True, save_embedding_layers=False)
    tok.save_pretrained(adapter)
    write_json(
        out / "complete.json",
        dict(
            metrics,
            adapter_sha256=hashlib.sha256(
                (adapter / "adapter_model.safetensors").read_bytes()
            ).hexdigest(),
        ),
    )


if __name__ == "__main__":
    main()
