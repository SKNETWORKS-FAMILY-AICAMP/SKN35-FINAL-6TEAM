"""marin.py 의 합성 반복, 실패 멈춤, 글자 수 상한, 묶음 해시 시험. OpenAI 대신 가짜 공급자를 쓴다."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tarfile
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("marin", ROOT / "eval" / "marin.py")
marin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(marin)

from engines.audio import wav_bytes  # noqa: E402


class Provider:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.calls = 0

    def synthesize(self, text: str) -> bytes:
        self.calls += 1
        if self.fail:
            raise marin.SpeechErrorForTest("끊김")
        return wav_bytes(np.zeros(2400, dtype=np.float32) + 0.1, 24_000)


marin.SpeechErrorForTest = type("SpeechErrorForTest", (Exception,), {})


def setup(tmp_path: Path, monkeypatch, provider: Provider) -> list[str]:
    splits = tmp_path / "splits.json"
    splits.write_text(json.dumps({"heldout": [1, 2]}), encoding="utf-8")
    kss = tmp_path / "kss.jsonl"
    kss.write_text(
        "".join(json.dumps({"id": i, "expanded": f"문장 {i}"}) + "\n" for i in range(4)),
        encoding="utf-8",
    )
    dev = tmp_path / "dev.jsonl"
    dev.write_text(
        json.dumps({"id": "dev01", "server": "가", "korean": "가"}) + "\n", encoding="utf-8"
    )
    monkeypatch.setattr(marin, "make_provider", lambda settings: provider)
    return [
        *("--out", str(tmp_path / "synth"), "--kss-texts", str(kss)),
        *("--splits", str(splits), "--dev", str(dev), "--sets", "kss,dev"),
    ]


def test_marin_writes_wavs_meta_and_hashed_tar(tmp_path, monkeypatch):
    provider = Provider()
    argv = setup(tmp_path, monkeypatch, provider)
    assert marin.main(argv) == 0
    out = tmp_path / "synth"
    meta = [json.loads(x) for x in (out / "marin" / "meta.jsonl").read_text("utf-8").splitlines()]
    assert len(meta) == provider.calls == 2 + 2 * 3
    assert all(m["path"].startswith("marin/wav/") and m["seconds"] == 0.1 for m in meta)
    info = json.loads((out / "marin" / "settings.json").read_text("utf-8"))
    assert info["voice"] and "key" not in json.dumps(info).lower()
    digest = hashlib.sha256((out / "marin.tar").read_bytes()).hexdigest()
    assert (out / "marin.tar.sha256").read_text().strip() == digest
    with tarfile.open(out / "marin.tar") as tar:
        names = tar.getnames()
    assert "marin/meta.jsonl" in names and all(n.startswith("marin/") for n in names)
    assert marin.main(argv) == 0  # 이미 만든 것은 다시 보내지 않는다
    assert provider.calls == 8


def test_marin_stops_after_repeated_failures(tmp_path, monkeypatch):
    provider = Provider(fail=True)
    argv = setup(tmp_path, monkeypatch, provider)
    assert marin.main([*argv, "--workers", "1"]) == 1
    assert provider.calls == marin.STOP_AFTER_FAILURES


def test_marin_refuses_over_char_limit(tmp_path, monkeypatch):
    provider = Provider()
    argv = setup(tmp_path, monkeypatch, provider)
    with pytest.raises(SystemExit):
        marin.main([*argv, "--max-chars", "3"])
    assert provider.calls == 0
