"""Run the verified PC V5 inference files on a CUDA Pod, without the dataset."""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from run import HERE, digest, unique_fields

BASE_FILES = (
    "config.json",
    "generation_config.json",
    "model.safetensors",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
)
STORE = Path("/workspace/buildwise-pc")
ROOT = HERE.parents[2]
# Use the CUDA PyTorch installation in the Runpod image. Keep the other model
# packages at the versions used by the desktop, in a disposable environment.
PACKAGES = (
    "transformers==4.55.4",
    "peft==0.17.1",
    "bitsandbytes==0.47.0",
    "accelerate==1.10.1",
    "safetensors==0.6.2",
    "tokenizers==0.21.4",
    "huggingface-hub==0.36.2",
)


def verify_files(root, base, model, revision, *, download=False):
    meta = json.loads((root / "release.json").read_bytes(), object_pairs_hook=unique_fields)
    if (
        meta["model"] != "v5/pc-v5"
        or meta["revision"] != revision
        or meta["base"] != model
        or [entry["file"] for entry in meta["files"]] != list(BASE_FILES)
    ):
        raise ValueError("V5 배포본과 기본 모델이 다릅니다.")
    adapter = root / "pc-v5/adapter"
    config = adapter / "adapter_config.json"
    if (
        digest(config) != meta["config_sha256"]
        or digest(adapter / "adapter_model.safetensors") != meta["adapter_sha256"]
    ):
        raise ValueError("어댑터 파일이 변경됐습니다.")
    spec = json.loads(config.read_bytes(), object_pairs_hook=unique_fields)
    if spec["revision"] != revision or spec["base_model_name_or_path"] != model:
        raise ValueError("어댑터가 다른 기본 모델을 가리킵니다.")
    for entry in meta["files"]:
        name = entry["file"]
        path = base / name
        expected = entry["sha256"]
        if download and not path.exists():
            base.mkdir(parents=True, exist_ok=True)
            url = f"https://huggingface.co/{model}/resolve/{revision}/{name}"
            print(f"기본 모델 다운로드 · {name}", flush=True)
            # Download on the local Pod disk. Only copy verified files to the volume.
            with TemporaryDirectory() as tmp:
                part = Path(tmp) / name
                with urlopen(url, timeout=120) as source, part.open("xb") as out:
                    shutil.copyfileobj(source, out, 1024 * 1024)
                if digest(part) != expected:
                    raise ValueError(f"기본 모델 다운로드 SHA-256 불일치 · {name}")
                with part.open("rb") as source, path.open("xb") as out:
                    shutil.copyfileobj(source, out, 1024 * 1024)
        if digest(path) != expected:
            raise ValueError(f"저장된 기본 모델 SHA-256 불일치 · {name}")
    return meta["adapter_sha256"]


def main():
    if sys.argv[1:] == ["setup"]:
        import torch

        if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
            raise SystemExit("CUDA BF16을 지원하는 PyTorch Pod가 필요합니다.")
        print(f"Pod GPU · {torch.cuda.get_device_name()} · PyTorch {torch.__version__}", flush=True)
        env = ROOT / ".venv"
        builder = (
            ["uv", "venv", "--seed", "--python", sys.executable]
            if shutil.which("uv")
            else [sys.executable, "-m", "venv"]
        )
        subprocess.run([*builder, "--system-site-packages", str(env)], check=True)
        python = str(env / "bin/python")
        subprocess.run(
            [python, "-m", "pip", "install", "--disable-pip-version-check", *PACKAGES],
            check=True,
        )
        subprocess.run([python, "-B", __file__, "serve"], check=True)
        return
    if sys.argv[1:] != ["serve"]:
        raise SystemExit("배포본은 runpod_pc.py connect로 실행하세요.")
    sys.path.insert(0, str(HERE.parent / "interior_sft"))
    import runtime
    from serve_intent import serve_model

    runtime.BASE = STORE / "base" / runtime.REV
    checksum = verify_files(ROOT, runtime.BASE, runtime.MODEL, runtime.REV, download=True)
    serve_model("v5", ROOT / "pc-v5", checksum)


if __name__ == "__main__":
    main()
