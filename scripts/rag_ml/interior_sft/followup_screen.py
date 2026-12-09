"""Quality-screen intact targets and verify the longer CUDA training length without an optimizer step."""

import gc
import json
from collections import Counter
from difflib import SequenceMatcher

from followup_data import DEST
from intent_data import digest, readlines, write_lines
from intent_screen import PLANNER, SOLVED, TASK, decisions, payload
from peft import LoraConfig, get_peft_model
from prepare import canonical
from runtime import encode_prompt, generate, load_model, load_tokenizer, torch
from serve import consultation_messages
from train import write_json


def judge_input(row):
    data = payload(row)
    data["history"] = "\n".join(
        ("고객 " if m["role"] == "user" else "판매자 ") + m["content"] for m in row["history"]
    )
    return data


def memory_probe(base, limit):
    base.requires_grad_(False)
    base.config.use_cache = False
    base.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model = get_peft_model(
        base,
        LoraConfig(r=8, lora_alpha=16, target_modules=["q_proj", "v_proj"], task_type="CAUSAL_LM"),
    ).train()
    ids = torch.ones((1, limit), device="cuda", dtype=torch.long)
    torch.cuda.reset_peak_memory_stats()
    logits = model(input_ids=ids[:, :-1], use_cache=False, logits_to_keep=256).logits[0]
    loss = torch.nn.functional.cross_entropy(logits.float(), ids[0, -256:])
    loss.backward()
    assert torch.isfinite(loss) and any(p.grad is not None for p in model.parameters())
    torch.cuda.synchronize()
    peak = torch.cuda.max_memory_allocated() / 2**20
    model.zero_grad(set_to_none=True)
    base = model.unload()
    base.gradient_checkpointing_disable()
    base.config.use_cache = True
    return base.eval(), peak


def main():
    if (DEST / "screening.json").exists():
        raise FileExistsError("Screening already complete")
    selection = json.loads((DEST / "selection.json").read_text("utf8"))
    for f, sha in selection["files"].items():
        assert digest(DEST / f) == sha
    tok = load_tokenizer()
    source = (
        readlines(DEST / "previously_screened.jsonl")
        + readlines(DEST / "new_candidates.jsonl")
        + readlines(DEST / "synthetic_train.jsonl")
    )
    mode = {r["id"]: "previous" for r in readlines(DEST / "previously_screened.jsonl")}

    def ntokens(row):
        turns = consultation_messages(row)
        return len(tok.apply_chat_template([*turns, dict(role="assistant", content=row["answer"])]))

    lengths = [ntokens(r) for r in source]
    cap = 1536 if max(lengths) > 1024 else 1024
    base = load_model().eval()
    try:
        base, peak = memory_probe(base, cap)
    except torch.OutOfMemoryError:
        del base
        gc.collect()
        torch.cuda.empty_cache()
        cap = 1024
        base, peak = memory_probe(load_model().eval(), cap)
    print("CUDA backward probe:", cap, "tokens,", round(peak, 1), "MiB", flush=True)
    held = readlines(DEST / "heldout.jsonl")
    dev = readlines(DEST / "dev.jsonl")
    criteria = []
    for r in [*held, *dev]:
        prompt = [
            dict(role="system", content=PLANNER),
            dict(role="user", content=json.dumps(judge_input(r), ensure_ascii=False)),
        ]
        ids = encode_prompt(tok, prompt)
        assert len(ids) < 8192
        notes = generate(base, tok, prompt, max_new_tokens=64)
        criteria.append(dict(id=r["id"], criterion=notes, attempt=TASK, resolved=SOLVED))
    write_lines(DEST / "criteria.jsonl", criteria)
    frozen = json.loads((DEST / "external_holdout.json").read_text("utf8"))["cases"]
    questions = [canonical(t["question"]) for c in frozen for t in c["turns"]] + [
        canonical(r["question"]) for r in held + dev
    ]
    # Compare all prior user turns as well as the current question against the sealed questions.
    checked = {}

    def near(text):
        key = canonical(text)
        if key not in checked:
            checked[key] = any(
                min(len(key), len(q)) * 2 >= 0.90 * (len(key) + len(q))
                and SequenceMatcher(None, key, q, autojunk=False).ratio() >= 0.9
                for q in questions
            )
        return checked[key]

    out = []
    audit = []
    keys = set()
    for i, r in enumerate(source, 1):
        row = dict(r)
        a = dict(id=r["id"], before=lengths[i - 1])
        size = a["before"]
        if size > 1024 and row.get("documents"):
            # Never discard trained-on evidence from a previously screened target without rechecking it.
            row["documents"] = []
            size = ntokens(row)
            a["removed_retrieval"] = True
        a["after"] = size
        pair = (canonical(r["question"]), canonical(r["answer"]))
        if size > cap:
            reason = "full_length"
        elif pair in keys:
            reason = "same_qa"
        elif any(
            near(t)
            for t in [r["question"], *(m["content"] for m in r["history"] if m["role"] == "user")]
        ):
            reason = "heldout_similar"
        elif r["source"] == "synthetic":
            reason = "synthetic_verified"
        elif mode.get(r["id"]) and not a.get("removed_retrieval"):
            reason = r["target_source"]
        else:
            score = decisions(base, tok, payload(row), row["answer"], intent=r["intents"])
            a["checks"] = score
            reason = (
                r.get("target_source", "seller_original")
                if score["resolved"]
                else "semantic_or_evidence"
            )
        if reason in ("seller_original", "local_teacher", "synthetic_verified"):
            keys.add(pair)
            row["target_source"] = reason
            # Explicitly distinguish having history from needing it to identify a referent or condition.
            if r["source"] != "synthetic":
                dependent = False
                if r["history"]:
                    instr = "Does answering the current Korean customer request require identifying an earlier referent, comparing options from an earlier turn, retaining or updating an earlier condition, or using earlier facts? Answer Yes or No. Mere presence of chat history is insufficient."
                    ctx = [
                        dict(role="system", content=instr),
                        dict(
                            role="user",
                            content=json.dumps(
                                dict(history=r["history"], question=r["question"]),
                                ensure_ascii=False,
                            ),
                        ),
                    ]
                    idx = torch.tensor([encode_prompt(tok, ctx)], device="cuda")
                    with torch.inference_mode():
                        scores = base(input_ids=idx, use_cache=False, logits_to_keep=1).logits[
                            0, -1
                        ]
                    choices = [tok.encode(v, add_special_tokens=False)[0] for v in ("Yes", "No")]
                    dependent = scores[choices].argmax().item() == 0
                row["depends_on_history"] = dependent
            out.append(row)
        a["outcome"] = reason
        audit.append(a)
        if i % 60 == 0:
            print("screened", i, "/", len(source), "used", len(out), flush=True)
    assert not {r["group"] for r in held + dev} & {r["group"] for r in out}
    write_lines(DEST / "train.jsonl", out)
    write_lines(DEST / "audit_rows.jsonl", audit)
    bysource = Counter(r["target_source"] for r in out)
    details = dict(
        total=len(out),
        groups=len({r["group"] for r in out}),
        with_history=sum(bool(r["history"]) for r in out),
        context_dependent=sum(r["depends_on_history"] for r in out),
        target_sources=bysource,
        sources=Counter(str(r["source"]) for r in out),
        outcomes=Counter(a["outcome"] for a in audit),
        max_length=cap,
        probe_peak_MiB=peak,
        before_over_1024=sum(n > 1024 for n in lengths),
        intact_over_1024=sum(ntokens(r) > 1024 for r in out),
        rare_pairs=sum(r["room_budget"] for r in out),
        rare_groups=len({r["group"] for r in out if r["room_budget"]}),
        train_sha=digest(DEST / "train.jsonl"),
        criteria_sha=digest(DEST / "criteria.jsonl"),
    )
    write_json(DEST / "screening.json", details)
    print(
        "Final training counts",
        dict(total=len(out), source=bysource, context_dependent=details["context_dependent"]),
        flush=True,
    )


if __name__ == "__main__":
    main()
