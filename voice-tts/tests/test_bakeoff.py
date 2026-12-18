"""겨루기 실행(가짜 엔진), 파드 입력 만들기, 파드 명세 시험."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
from argparse import Namespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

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
    # 파일 창구 토큰은 해시만 넘기고 원문은 요청 본문 어디에도 없다.
    assert "FILE_TOKEN" not in spec["env"]
    assert spec["env"]["FILE_TOKEN_SHA256"] == hashlib.sha256(("t" * 40).encode()).hexdigest()
    assert "t" * 40 not in json.dumps(spec)


def test_job_spec_refuses_script_outside_voice_tts():
    try:
        podspec.job_boot("a" * 40, "../etc/x.sh")
    except SystemExit:
        return
    raise AssertionError("voice-tts 밖 경로를 받았다")


def test_pod_start_has_shutdown_file_second_timer_and_key_check():
    start = podspec.START
    assert '[ -e "$W/out/in/SHUTDOWN" ] && d=0' in start
    assert "sleep $((H - NOW + 60))" in start
    assert 'python3 "$W/podkey.py" check > "$W/out/logs/guard.txt"' in start
    assert '"step":"guard"' in start
    bash = shutil.which("bash")
    probe = (
        subprocess.run([bash, "-c", "echo ok"], capture_output=True, text=True) if bash else None
    )
    if not probe or probe.stdout.strip() != "ok":
        pytest.skip("bash 가 없다")
    result = subprocess.run([bash, "-n", "-c", start], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def podkey_source() -> str:
    head = "cat > \"$W/podkey.py\" <<'EOF'\n"
    start = podspec.START.index(head) + len(head)
    return podspec.START[start : podspec.START.index("\nEOF\n", start) + 1]


def test_podkey_reads_and_terminates_only_its_own_pod(tmp_path):
    seen = []

    class Graphql(BaseHTTPRequestHandler):
        def do_POST(self):
            query = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["query"]
            seen.append((self.headers["Authorization"], query))
            pod = {"pod": {"id": "pod123", "desiredStatus": "RUNNING"}}
            data = json.dumps(
                {"data": pod if query.startswith("query") else {"podTerminate": None}}
            )
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data.encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Graphql)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    script = tmp_path / "podkey.py"
    script.write_bytes(podkey_source().encode("utf-8"))
    key = secrets.token_hex(8)
    env = {**os.environ, "RUNPOD_POD_ID": "pod123", "RUNPOD_API_KEY": key}
    env["RUNPOD_GRAPHQL_URL"] = f"http://127.0.0.1:{server.server_address[1]}/graphql"

    def call(*args):
        return subprocess.run(
            [sys.executable, str(script), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    try:
        check, kill = call("check"), call()
        env["RUNPOD_POD_ID"] = "other"
        wrong = call("check")
    finally:
        server.shutdown()
    assert check.returncode == 0 and check.stdout.startswith("ok")
    assert kill.returncode == 0
    assert wrong.returncode == 1  # 답에 자기 파드가 없으면 실패로 본다
    assert seen[0] == (
        f"Bearer {key}",
        'query { pod(input: {podId: "pod123"}) { id desiredStatus } }',
    )
    assert seen[1][1] == 'mutation { podTerminate(input: {podId: "pod123"}) }'
