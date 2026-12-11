"""Recover private AI Hub answers locally. Outputs contain licensed conversations."""

import csv
import hashlib
import io
import json
import re
import tarfile
import unicodedata
import zipfile
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "var/buildwise-interior/llama-sft"
DATA = next(
    p
    for v in ("var", "var/var")
    if (p := ROOT / v / "buildwise-interior/supervised_qa")
    .joinpath("source_files/aihub_102_all.tar")
    .is_file()
)


def rows(name):
    return [json.loads(line) for line in (DATA / name).read_text("utf-8").splitlines()]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", text)
    return "".join(
        ch
        for i, ch in enumerate(text)
        if ch.isalnum()
        or (ch in ".~–-±+" and (text[i - 1 : i].isdigit() or text[i + 1 : i + 2].isdigit()))
    )


def pair_key(q, a):
    return sha(
        json.dumps([canonical(q), canonical(a)], ensure_ascii=False, separators=(",", ":")).encode()
    )


def save(name, values):
    with (OUT / name).with_suffix(".tmp").open("w", encoding="utf8", newline="\n") as stream:
        for value in values:
            print(json.dumps(value, ensure_ascii=False), file=stream)
    (OUT / name).with_suffix(".tmp").replace(OUT / name)


def msg(role, text):
    return {"role": role, "content": text.strip()}


def recover_102(refs, inventory):
    archive = DATA / "source_files/aihub_102_all.tar"
    assert sha(archive.read_bytes()) == inventory["archive_sha256"]
    by_id = defaultdict(list)
    for r in refs:
        by_id[r["source_split"], r["conversation_id"]].append(r)
    selected, histories = {}, defaultdict(dict)
    with tarfile.open(archive) as t:
        for member in t:
            split = "Training" if "/1.Training/" in member.name else "Validation"
            blob = t.extractfile(member).read()
            assert sha(blob) == inventory["files"][split]["sha256"]
            with zipfile.ZipFile(io.BytesIO(blob)) as z:
                for file in z.namelist():
                    if not file.endswith(".csv"):
                        continue
                    with z.open(file) as stream:
                        for row in csv.DictReader(
                            io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")
                        ):
                            group = split, row["상담번호"]
                            if group not in by_id:
                                continue
                            idx, turn = int(row["IDX"]), int(row["상담내순번"])
                            qa, speaker, kind, text = (
                                row[k].strip() for k in ("QA번호", "발화자", "QA여부", "발화문")
                            )
                            selected[split, file, idx] = (
                                group[1],
                                qa,
                                turn,
                                speaker,
                                kind,
                                text,
                            )
                            # A survey single Q/A and a store visit can share a numeric ID.
                            if turn <= 2 and qa == group[1]:
                                continue
                            hist = histories[split, file, group[1]]
                            value = speaker, text
                            if turn in hist and hist[turn] != value:
                                value = None
                            hist[turn] = value
    for r in refs:
        group = r["source_split"], r["conversation_id"]
        raw = [selected.get((group[0], r["csv"], n)) for n in r["csv_rows"]]
        qs, qe, ans, end = r["turns"]
        reason = None
        history, question, answer = [], "", ""
        if (
            ans != qe + 1
            or len(raw) != end - qs + 1
            or any(
                not v
                or v[:3] != (group[1], r["qa_id"], n)
                or v[3:5] != (("c", "q") if n < ans else ("s", "a"))
                for n, v in enumerate(raw, qs)
            )
        ):
            reason = "locator_role_or_span_mismatch"
        else:
            question = " ".join(v[5] for v in raw[: ans - qs])
            answer = " ".join(v[5] for v in raw[ans - qs :])
            if qs > 1:
                previous = histories[group[0], r["csv"], group[1]]
                for n in sorted(k for k in previous if k < qs):
                    v = previous[n]
                    if not v or v[0] not in ("c", "s"):
                        reason = "ambiguous_prior_turn"
                        break
                    history.append(msg("user" if v[0] == "c" else "assistant", v[1]))
                # Gaps can mean a different officially distributed split contains turns.
                # Never borrow those turns. A follow-up needs its immediate context.
                if len(history) != qs - 1:
                    reason = "missing_prior_context"
        yield record(102, group[0], group[1], history, question, answer, r, reason)


def recover_544(refs, inventory):
    archive = DATA / "source_files/aihub_544_shopping.tar"
    assert sha(archive.read_bytes()) == inventory["files"][archive.name]["sha256"]
    with tarfile.open(archive) as t:
        for member in t:
            file = Path(member.name).name.removesuffix(".part0")
            blob = t.extractfile(member).read()
            assert sha(blob) == inventory["files"][file]["sha256"]
            if file[1] != "S":
                continue
            with zipfile.ZipFile(io.BytesIO(blob)) as z:
                names = {Path(n).name: n for n in z.namelist() if n.endswith(".txt")}
                assert len(names) == sum(n.endswith(".txt") for n in z.namelist())
                for r in refs:
                    if r["split"][0] != file[0]:
                        continue
                    blob = z.read(names[Path(r["metadata"]["raw_member"]).name])
                    assert sha(blob) == r["metadata"]["source_sha256"]
                    parsed = [
                        re.fullmatch(r"\s*([AB])\s*[.]\s*(.*)", line.strip())
                        for line in blob.decode("utf-8-sig").splitlines()
                        if line.strip()
                    ]
                    qs, qe = r["question_turns"]
                    ans, end = r["answer_turns"]
                    cust, agent = r["customer_speaker"], r["agent_speaker"]
                    reason, history, q, a = None, [], "", ""
                    if (
                        not 1 <= qs <= qe < ans <= end <= len(parsed)
                        or ans != qe + 1
                        or r["context_before_question_through_turn"] != qs - 1
                        or agent == cust
                        or any(not v for v in parsed[:end])
                        or any(v[1] != cust for v in parsed[qs - 1 : qe])
                        or any(v[1] != agent for v in parsed[ans - 1 : end])
                    ):
                        reason = "locator_role_or_span_mismatch"
                    else:
                        history = [
                            msg("user" if v[1] == cust else "assistant", v[2])
                            for v in parsed[: qs - 1]
                        ]
                        q, a = (
                            " ".join(v[2] for v in part).strip()
                            for part in (parsed[qs - 1 : qe], parsed[ans - 1 : end])
                        )
                        if (q, a) != (r["question"], r["answer"]):
                            reason = "raw_text_mismatch"
                    yield record(544, r["split"], r["conversation_id"], history, q, a, r, reason)


def record(source, split, group, history, question, answer, r, reason):
    key = r["pair_sha256"]
    if not reason and pair_key(question, answer) != key:
        reason = "pair_hash_mismatch"
    if not reason and (
        not question.strip() or not answer.strip() or canonical(question) == canonical(answer)
    ):
        reason = "empty_or_question_echo"
    if not reason and re.fullmatch(
        r"(?:네|넵|예|아니요|감사합니다|고맙습니다|안녕하세요|잠시만요|알겠습니다)[\s.!~]*",
        answer.strip(),
    ):
        reason = "acknowledgment_only"
    # Flag an explicit price/measurement query answered solely on a different attribute.
    if (
        not reason
        and re.search(r"얼마|가격|몇\s*(?:센치|센티|cm)", question, re.I)
        and re.fullmatch(
            r"(?:네[, .]+)?(?:색상|색깔|소재|재질)(?:은|는|이|가).{1,25}(?:입니다|이에요|예요|있어요)[.!~ ]*",
            answer.strip(),
        )
        and not re.search(r"색|소재|재질", question)
    ):
        reason = "answer_addresses_different_attribute"
    if not reason and re.search(
        r"(?:\b01[016789][ -]?\d{3,4}[ -]?\d{4}\b|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|<\|[^<>]*\|>)",
        "\n".join([v["content"] for v in history] + [question, answer]),
    ):
        reason = "personal_contact_or_control_token"
    return dict(
        id=key,
        source=source,
        split=split,
        group=f"{source}/{group}",
        history=history,
        question=question,
        answer=answer,
        reason=reason,
        room_budget=r.get("room_and_budget", False),
    )


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    refs = rows("aihub_102_furniture_refs.jsonl")
    qa = [r for r in rows("qa.jsonl") if r["source_id"] == "aihub-544"]
    inventories = [
        json.loads((DATA / f"aihub_{s}_full_inventory.json").read_text("utf8")) for s in (102, 544)
    ]
    assert (
        sha((DATA / "aihub_102_furniture_refs.jsonl").read_bytes()) == inventories[0]["refs_sha256"]
    )
    all_rows = [*recover_102(refs, inventories[0]), *recover_544(qa, inventories[1])]
    assert len(all_rows) == len(refs) + len(qa) == 8562
    val = [r for r in all_rows if r["split"] == "Validation"]
    train = [r for r in all_rows if r["split"] == "Training"]
    val_groups, val_ids = {r["group"] for r in val}, {r["id"] for r in val}
    valid_questions = {canonical(r["question"]) for r in val}
    # Build a shortlist from shared character trigrams, then compare Q and A independently.
    grams = defaultdict(set)
    valid_text = [(canonical(r["question"]), canonical(r["answer"])) for r in val]
    for i, (q, _) in enumerate(valid_text):
        for j in range(len(q) - 2):
            grams[q[j : j + 3]].add(i)
    kept, excluded, seen = defaultdict(list), [], set()
    for r in val + train:
        reason = r.pop("reason")
        if r["split"] == "Training" and r["group"] in val_groups:
            reason = reason or "validation_conversation_id"
        if not reason and r["split"] == "Training":
            q, a = canonical(r["question"]), canonical(r["answer"])
            if q in valid_questions or any(
                canonical(m["content"]) in valid_questions
                for m in r["history"]
                if m["role"] == "user"
            ):
                reason = "validation_question_in_training_input"
            else:
                shortlist = set().union(*(grams.get(q[j : j + 3], ()) for j in range(len(q) - 2)))
                for i in shortlist:
                    vq, va = valid_text[i]
                    if min(len(q), len(vq)) * 2 < 0.9 * (len(q) + len(vq)) or min(
                        len(a), len(va)
                    ) * 2 < 0.9 * (len(a) + len(va)):
                        continue
                    if (
                        SequenceMatcher(None, q, vq, autojunk=False).ratio() >= 0.90
                        and SequenceMatcher(None, a, va, autojunk=False).ratio() >= 0.90
                    ):
                        reason = "near_validation_pair"
                        break
        if r["id"] in seen:
            reason = reason or "duplicate_pair"
        if reason:
            excluded.append(
                {k: r[k] for k in ("id", "source", "split", "group")} | {"reason": reason}
            )
        else:
            kept[r["split"]].append(r)
            seen.add(r["id"])
    assert not ({r["group"] for r in kept["Training"]} & val_groups)
    assert not ({r["id"] for r in kept["Training"]} & val_ids)
    # Freeze all validation references and a reproducible per-source subset before optimization.
    save("train.jsonl", kept["Training"])
    save("validation.jsonl", kept["Validation"])
    heldout = []
    for source in (102, 544):
        subset = sorted(
            (r for r in kept["Validation"] if r["source"] == source),
            key=lambda r: (
                not bool(r["history"]),
                sha(("holdout-v1/" + r["id"]).encode()),
            ),
        )
        groups = set()
        for row in subset:
            if row["group"] not in groups:
                heldout.append(row)
                groups.add(row["group"])
            if len(groups) == 12:
                break
    save("heldout.jsonl", heldout)
    save("exclusions.jsonl", excluded)
    report = dict(
        candidates=dict(Counter(f"{r['source']}/{r['split']}" for r in all_rows)),
        before_overlap_groups=len({r["group"] for r in train} & val_groups),
        before_overlap_pairs=len({r["id"] for r in train} & val_ids),
        retained={k: len(v) for k, v in kept.items()},
        exclusions=dict(Counter(r["reason"] for r in excluded)),
        after_overlap_groups=0,
        after_overlap_pairs=0,
        holdout=len(heldout),
        room_budget_pairs=sum(r["room_budget"] for r in all_rows),
        room_budget_groups=len({r["group"] for r in all_rows if r["room_budget"]}),
        retained_room_budget_pairs=sum(r["room_budget"] for r in kept["Training"]),
        files={
            f: sha((OUT / f).read_bytes())
            for f in (
                "heldout.jsonl",
                "train.jsonl",
                "validation.jsonl",
                "exclusions.jsonl",
            )
        },
    )
    (OUT / "audit.json").write_text(json.dumps(report, indent=2), "utf8")
    print(json.dumps({k: v for k, v in report.items() if k != "files"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
