"""겨루기 실행(가짜 엔진), 파드 입력 만들기, 파드 명세 시험."""

from __future__ import annotations

import importlib.util
import json
import sys
from argparse import Namespace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


run = load("bakeoff_run", "bakeoff/run.py")
inputs = load("bakeoff_inputs", "bakeoff/inputs.py")
podspec = load("podspec", "tools/podspec.py")


def write_jsonl(path: Path, rows: list[dict]) -> Path:
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    return path


def fixture(tmp_path: Path) -> dict:
    splits = tmp_path / "splits.json"
    splits.write_text(json.dumps({"heldout": [3, 5]}), encoding="utf-8")
    kss = write_jsonl(
        tmp_path / "kss.jsonl", [{"id": i, "expanded": f"문장 {i} 이에요."} for i in range(6)]
    )
    dev = write_jsonl(
        tmp_path / "dev.jsonl",
        [{"id": "dev01", "server": "알티엑스예요.", "korean": "알티엑스예요."}],
    )
    qa = write_jsonl(tmp_path / "qa.jsonl", [{"id": "qa001-1", "server": "네, 맞아요."}])
    reference = tmp_path / "reference.json"
    reference.write_text(
        json.dumps({"id": 1, "text": "기준 문장이에요.", "wav": str(tmp_path / "ref.wav")}),
        encoding="utf-8",
    )
    return {"splits": splits, "kss": kss, "dev": dev, "qa": qa, "reference": reference}


def test_build_items_puts_first_seed_first(tmp_path):
    f = fixture(tmp_path)
    items = run.build_items(
        {"kss", "dev", "qa"},
        splits=f["splits"],
        kss_texts=f["kss"],
        dev=f["dev"],
        qa=f["qa"],
        dev_seeds=[1, 2, 3],
    )
    assert len(items) == 2 + 2 * 3 + 1
    seeds = [item["seed"] for item in items]
    assert seeds[:5] == [1, 1, 1, 1, 1]
    assert set(seeds[5:]) == {2, 3}
    assert {i["item"] for i in items if i["set"] == "kss"} == {"kss00003", "kss00005"}


def test_run_with_fake_engine_writes_wavs_and_resumes(tmp_path):
    f = fixture(tmp_path)
    out = tmp_path / "synth"
    argv = [
        "--engine", "fake", "--label", "fake", "--out", str(out), "--reference", str(f["reference"]),
        "--kss-texts", str(f["kss"]), "--splits", str(f["splits"]), "--dev", str(f["dev"]), "--qa", str(f["qa"]),
    ]  # fmt: skip
    assert run.main(argv) == 0
    meta = [
        json.loads(line)
        for line in (out / "fake" / "meta.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(meta) == 9
    assert all(m["error"] is None and m["native_rate"] == 24_000 for m in meta)
    assert all("\\" not in m["path"] and (out / m["path"]).exists() for m in meta)
    settings = json.loads((out / "fake" / "settings.json").read_text(encoding="utf-8"))
    assert settings["items"] == 9
    assert run.main(argv) == 0  # 다시 돌리면 이미 만든 WAV 는 건너뛴다
    assert len((out / "fake" / "meta.jsonl").read_text(encoding="utf-8").splitlines()) == 9


def test_trunc_rows_drop_sealed_and_keep_only_id_and_server():
    sentences = [
        {"id": f"qa{i}", "server": f"s{i}", "written": f"w{i}", "korean": f"k{i}"} for i in range(4)
    ]
    rows = inputs.trunc_rows(sentences, [{"id": "qa1"}, {"id": "qa3"}])
    assert rows == [{"id": "qa0", "server": "s0"}, {"id": "qa2", "server": "s2"}]


def test_write_with_hash_writes_matching_sha(tmp_path):
    path = tmp_path / "x.jsonl"
    digest = inputs.write_with_hash(path, [{"id": "a", "server": "가"}])
    assert path.with_name("x.jsonl.sha256").read_text().strip() == digest == inputs.sha256(path)


def test_job_spec_fetches_only_voice_tts_and_keeps_watchdog(tmp_path):
    token = tmp_path / "token"
    token.write_text("t" * 40, encoding="utf-8")
    args = Namespace(
        role="job", name="voice-bakeoff", sha="a" * 40, token_file=token, boot=None,
        script="voice-tts/bakeoff/pod_bakeoff.sh", image="img", cloud="SECURE", cpu=None, vcpu=2,
        gpu="NVIDIA RTX A5000", min_cuda="12.8", disk=80, life_min=45, hard_min=300, data_center=None,
    )  # fmt: skip
    spec = podspec.body(args)
    boot = spec["env"]["BOOT"]
    assert "echo voice-tts/ > .git/info/sparse-checkout" in boot
    assert f"origin {'a' * 40}" in boot
    assert boot.endswith("exec bash voice-tts/bakeoff/pod_bakeoff.sh")
    assert spec["gpu"] == {"id": "NVIDIA RTX A5000", "count": 1, "minCudaVersion": "12.8"}
    assert "runpodctl remove pod" in spec["cmd"][0]
    assert spec["env"]["HARD_MIN"] == "300"


def test_job_spec_refuses_script_outside_voice_tts():
    try:
        podspec.job_boot("a" * 40, "../etc/x.sh")
    except SystemExit:
        return
    raise AssertionError("voice-tts 밖 경로를 받았다")
