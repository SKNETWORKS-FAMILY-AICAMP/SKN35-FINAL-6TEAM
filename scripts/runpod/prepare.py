"""Stage only verified inference assets for the private Serverless image."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "var/buildwise-serverless"
QWEN = "https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/resolve/3885219b6810b007914f3a7950a8d1b469d598a5/Qwen3.5-9B-Q4_K_M.gguf"
LLAMA = "https://github.com/ggml-org/llama.cpp/releases/download/b13065/llama-b13065-bin-ubuntu-cuda-12.8-x64.tar.gz"


def verify(path, expected):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"SHA-256 불일치 · {path.name}")
    print(f"검증 완료 · {path.name}", flush=True)


def stage(download):
    env = dotenv_values(ROOT / ".env", interpolate=False)
    release = os.environ.get("BUILDWISE_PC_RELEASE") or env.get("BUILDWISE_PC_RELEASE")
    if not re.fullmatch("[0-9a-f]{64}", release or ""):
        raise ValueError("검증한 PC V5 ZIP의 BUILDWISE_PC_RELEASE가 필요합니다.")
    archive = ROOT / f"var/buildwise-pc/runpod/pc-v5-{release}.zip"
    verify(archive, release)
    with zipfile.ZipFile(archive) as z:
        meta = json.loads(z.read("release.json"))
    revision = meta["revision"]
    if (
        meta["model"] != "v5/pc-v5"
        or meta["base"] != "unsloth/Meta-Llama-3.1-8B-Instruct-bnb-4bit"
        or not re.fullmatch("[0-9a-f]{40}", revision)
    ):
        raise ValueError("PC V5 기본 모델을 확인하세요.")
    files = {
        "llama.tar.gz": (
            LLAMA,
            "e40ed9eee0bc1f280b377d01a4756155f8b401c0b3ea83aa440cc4d7a8f8d7d2",
        ),
        "qwen.gguf": (
            QWEN,
            "03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8",
        ),
    }
    for entry in meta["files"]:
        name = entry["file"]
        if not re.fullmatch(r"[a-z_]+\.(?:json|safetensors)", name):
            raise ValueError("잘못된 기본 모델 파일명")
        files[f"base/{revision}/{name}"] = (
            f"https://huggingface.co/{meta['base']}/resolve/{revision}/{name}",
            entry["sha256"],
        )
    checks = [f"{release}  pc-v5.zip"]
    bundle = ASSETS / "pc-v5.zip"
    if download:
        ASSETS.mkdir(exist_ok=True, mode=0o700)
        if not bundle.exists():
            with archive.open("rb") as src, bundle.open("xb") as dst:
                shutil.copyfileobj(src, dst)
    verify(bundle, release)
    for name, (url, checksum) in files.items():
        target = ASSETS / name
        if download and not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            print(f"다운로드 · {name}", flush=True)
            temp = target.with_suffix(".partial")
            subprocess.run(
                [
                    "curl",
                    "-q",
                    "--proto",
                    "=https",
                    "--proto-redir",
                    "=https",
                    "-fsSL",
                    "--retry",
                    "3",
                    "--connect-timeout",
                    "20",
                    "--speed-limit",
                    "1024",
                    "--speed-time",
                    "80",
                    "-C",
                    "-",
                    "-o",
                    str(temp),
                    url,
                ],
                check=True,
            )
            verify(temp, checksum)
            temp.rename(target)
        else:
            verify(target, checksum)
        checks.append(f"{checksum}  {name}")
    manifest = ASSETS / "checksums.txt"
    expected = "\n".join(checks) + "\n"
    if download:
        manifest.write_text(expected, encoding="ascii")
    if manifest.read_text("ascii") != expected:
        raise ValueError("빌드 파일 목록이 다릅니다.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true")
    stage(parser.parse_args().download)
