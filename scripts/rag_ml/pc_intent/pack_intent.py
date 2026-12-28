"""본체 프로젝트 루트에서 실행한다. 의도 V1~V4 어댑터와 완료 기록만 ZIP으로 묶는다."""

import hashlib
import json
import zipfile
from pathlib import Path

TRAIN = (3107, 4457, 6257, 8357)
FILES = (
    "complete.json",
    "adapter/adapter_config.json",
    "adapter/adapter_model.safetensors",
)


def validate(number, files):
    meta = json.loads(files["complete.json"])
    if not meta["step"] == meta["total"] == TRAIN[number - 1]:
        raise ValueError(f"V{number} 학습 건수 또는 완료 기록 불일치")
    if hashlib.sha256(files[FILES[2]]).hexdigest() != meta["adapter_sha256"]:
        raise ValueError(f"V{number} 가중치 체크섬 불일치")


def pack(root):
    out = root / "pc-v1-v4.zip"
    folders = [root / f"intent-v{n}/runs/pc-v{n}" for n in range(1, 5)]
    for n, folder in enumerate(folders, 1):
        validate(n, {name: (folder / name).read_bytes() for name in FILES})
    with zipfile.ZipFile(out, "x", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        for folder in folders:
            for name in FILES:
                archive.write(folder / name, folder.name + "/" + name)
    return out


if __name__ == "__main__":
    print(pack(Path.cwd() / "var/buildwise-pc"))
