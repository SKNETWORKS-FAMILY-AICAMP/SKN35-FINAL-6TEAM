"""승인된 PC 상담 평가에 필요한 파일만 로컬에서 묶는다. 전송 및 과금 동작은 없다."""

import argparse
import os
import tarfile
from pathlib import Path

import expanded
from pod_eval import sha

HERE = Path(__file__).resolve().parent
BASE_MODEL = "base/model.safetensors"


def files(root):
    meta = expanded.v7.read(root / "manifest.json")
    if meta["prompts"] != sha(root / "inputs.jsonl"):
        raise ValueError("맥북에서 생성한 시험 입력 변경")
    paths = {
        "pod_eval.py": HERE / "pod_eval.py",
        "pod_job.py": HERE / "pod_job.py",
        "runtime.py": expanded.pc.SHARED / "runtime.py",
        "evaluate.sh": HERE / "evaluate.sh",
        "inputs.jsonl": root / "inputs.jsonl",
        "manifest.json": root / "manifest.json",
    }
    revision = meta["revision"]
    if (
        revision
        != expanded.v7.read(root.parent / "reply-v12/manifest.json")["revision"]
    ):
        raise ValueError("기준 모델 리비전 불일치")
    for name, folder in expanded.adapters(revision).items():
        for file in ("adapter_model.safetensors", "adapter_config.json"):
            paths[f"models/{name}/{file}"] = folder / file
    for file in (
        "config.json",
        "generation_config.json",
        "model.safetensors",
        "special_tokens_map.json",
        "tokenizer.json",
        "tokenizer_config.json",
    ):
        paths["base/" + file] = (
            expanded.pc.ROOT / "var/buildwise-serverless/base" / revision / file
        )
    return paths


def anonymize(info):
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    return info


def prepare(root, archive=None):
    paths = files(root)
    frozen = (root.parent / "reply-v12-report/gpu-inputs.sha256").read_text()
    lines = []
    for name, path in paths.items():
        if not path.is_file() or path.is_symlink():
            raise ValueError(name)
        digest = sha(path)
        if (
            name.startswith("base/")
            and f"{digest}  {path.relative_to(expanded.pc.ROOT)}"
            not in frozen.splitlines()
        ):
            raise ValueError("기준 모델 변경")
        lines.append(f"{digest}  {name}\n")
    sums = root / "SHA256SUMS"
    if not sums.exists():
        with sums.open("x") as f:
            f.writelines(lines)
    if sums.read_text() != "".join(lines):
        raise ValueError("이미 고정한 입력과 현재 파일이 다릅니다.")
    if archive:
        with tarfile.open(archive, "x:gz", compresslevel=1) as bundle:
            for name, path in paths.items():
                if name == "runtime.py":
                    # 공용 모듈은 __file__에서 저장소 상위 디렉터리를 세 단계 거슬러 올라간다.
                    nested = "scripts/rag_ml/interior_sft/runtime.py"
                    bundle.add(path, arcname=nested, recursive=False, filter=anonymize)
                    link = tarfile.TarInfo(name)
                    link.type = tarfile.SYMTYPE
                    link.linkname = nested
                    bundle.addfile(link)
                elif name != BASE_MODEL:
                    bundle.add(path, arcname=name, recursive=False, filter=anonymize)
            bundle.add(sums, arcname="SHA256SUMS", filter=anonymize)
    print("PASS", len(paths), "파일 대조", sha(sums))


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    prepare(expanded.ROOT, parser.parse_args().archive)
