"""검증된 어댑터 5개와 합성 입력, 실행 코드만 로컬에 묶는다. 네트워크 동작은 없다."""

import argparse
import hashlib
import io
import json
import tarfile
import zipfile
from pathlib import Path

from intent_retest import BASE, OUT, read_rows, release
from pack_intent import FILES, validate
from run import HERE, unique_fields
from runpod_pc import NOTICE

V12 = HERE.parent / "pc_sft/v12"


def from_zip(archive, number):
    files = {}
    for name in FILES:
        suffix = f"/pc-v{number}/{name}"
        matches = [
            entry
            for entry in archive.infolist()
            if ("/" + entry.filename.replace("\\", "/")).endswith(suffix)
        ]
        if len(matches) != 1 or matches[0].file_size > (
            64 * 1024 * 1024 if name.endswith(".safetensors") else 65536
        ):
            raise ValueError(f"파일 누락·중복 또는 크기 초과 {suffix}")
        files[name] = archive.read(matches[0])
    validate(number, files)
    return files


def layout(blob):
    size = int.from_bytes(blob[:8], "little")
    if not 0 < size < 1_000_000 or size + 8 >= len(blob):
        raise ValueError("safetensors 파일 머리말 오류")
    info = json.loads(blob[8 : 8 + size], object_pairs_hook=unique_fields)
    info.pop("__metadata__", None)
    return {k: (v["shape"], v["dtype"]) for k, v in info.items()}, len(blob) - 8 - size


def adapters(path, folder):
    v5 = folder / "pc-v5/adapter"
    config = (v5 / "adapter_config.json").read_bytes()
    weights = (v5 / "adapter_model.safetensors").read_bytes()
    spec = json.loads(config)
    layers = layout(weights)
    seen = {hashlib.sha256(weights).digest()}
    output = {
        "models/v5/adapter_config.json": config,
        "models/v5/adapter_model.safetensors": weights,
    }
    with zipfile.ZipFile(path) as archive:
        for n in range(1, 5):
            files = from_zip(archive, n)
            cfg = json.loads(files[FILES[1]], object_pairs_hook=unique_fields)
            blob = files[FILES[2]]
            sha = hashlib.sha256(blob).digest()
            if set(cfg["target_modules"]) != set(spec["target_modules"]):
                raise ValueError("LoRA 대상 불일치")
            cfg["target_modules"] = spec["target_modules"]
            if cfg != spec or layout(blob) != layers or sha in seen:
                raise ValueError(f"V{n} 설정·형상·중복 가중치 확인 필요")
            seen.add(sha)
            output[f"models/v{n}/adapter_config.json"] = files[FILES[1]]
            output[f"models/v{n}/adapter_model.safetensors"] = blob
    return output


def script():
    # 기존 검증된 V12와 같은 공개 모델·고정 CUDA 패키지 설치 단계만 재사용한다.
    setup, boundary, _ = (
        (V12 / "evaluate.sh").read_text("utf8").partition("python -B pod_eval.py\n")
    )
    if not boundary or "sha256sum --check" not in setup:
        raise ValueError("공용 평가 환경 변경")
    return (
        setup.replace("/workspace/pc12eval", "/workspace/pcintent")
        + 'export PYTHONPATH="$PWD/scripts/rag_ml/interior_sft"\n'
        "python -B pod_intent.py\n"
        "test \"$(find intent-results -type f -name '*.json' | wc -l)\" -eq 6\n"
        "sha256sum intent-results/*.json > intent-results.sha256\n"
        "echo OUTPUTS_VERIFIED\n"
    ).encode()


def pack(path, target):
    read_rows()
    folder, meta = release()
    files = adapters(path, folder)
    files.update(
        {
            "pod_job.py": (V12 / "pod_job.py").read_bytes(),
            "pod_intent.py": (HERE / "pod_intent.py").read_bytes(),
            "scripts/rag_ml/interior_sft/runtime.py": (
                HERE.parent / "interior_sft/runtime.py"
            ).read_bytes(),
            "evaluate.sh": script(),
            "inputs.jsonl": (OUT / "inputs.jsonl").read_bytes(),
            "intent-spec.json": (OUT / "intent-spec.json").read_bytes(),
            "NOTICE.txt": NOTICE.encode(),
        }
    )
    base = BASE / meta["revision"]
    for entry in meta["files"]:
        if entry["file"] != "model.safetensors":
            files["base/" + entry["file"]] = (base / entry["file"]).read_bytes()
    hashes = {key: hashlib.sha256(data).hexdigest() for key, data in files.items()}
    hashes["base/model.safetensors"] = next(
        x["sha256"] for x in meta["files"] if x["file"] == "model.safetensors"
    )
    checks = "".join(f"{h}  {k}\n" for k, h in sorted(hashes.items())).encode()
    sums = OUT / "SHA256SUMS"
    if sums.exists() and sums.read_bytes() != checks:
        raise ValueError("기존 입력 변경")
    files["SHA256SUMS"] = checks
    with tarfile.open(target, "x:gz", compresslevel=1) as bundle:
        for key, content in sorted(files.items()):
            info = tarfile.TarInfo(key)
            info.size = len(content)
            info.mode = 0o600
            bundle.addfile(info, io.BytesIO(content))
    if not sums.exists():
        with sums.open("xb") as f:
            f.write(checks)
    print("PASS", len(files), "files", target.stat().st_size, "bytes")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("zip", type=Path)
    p.add_argument("target", type=Path)
    args = p.parse_args()
    pack(args.zip, args.target)
