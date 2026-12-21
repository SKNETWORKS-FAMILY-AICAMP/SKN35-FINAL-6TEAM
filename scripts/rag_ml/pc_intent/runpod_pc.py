"""Prepare PC V5 locally, or deploy/connect to an already running Runpod Pod."""

import argparse
import hashlib
import ipaddress
import json
import os
import re
import shlex
import subprocess
import sys
import zipfile
from http.client import HTTPException, HTTPSConnection
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import dedent

ROOT = Path(__file__).resolve().parents[3]
OUTPUT = ROOT / "var/buildwise-pc/runpod"
PC = "scripts/rag_ml/pc_intent"
COMMON = "scripts/rag_ml/interior_sft"
SOURCES = (
    f"{PC}/run.py",
    f"{PC}/serve_intent.py",
    f"{PC}/structured.py",
    f"{PC}/runpod_worker.py",
    f"{COMMON}/runtime.py",
    f"{COMMON}/serve.py",
)
WEIGHTS = ("adapter_config.json", "adapter_model.safetensors")
NOTICE = (
    "BUILDWISE PC V5 · Built with Llama 3.1\n"
    "학습에 사용한 AI Hub 소상공인 고객 주문 질의-응답 텍스트(102)는 "
    "한국지능정보사회진흥원의 사업 결과입니다. 이 추론 패키지에는 원문이 없습니다.\n"
)


def pack():
    from run import digest, dumps
    from runpod_worker import BASE_FILES
    from serve_intent import resolve_run, verify

    data, folder = resolve_run("v5", "pc-v5")
    cfg = json.loads((folder / "run.json").read_bytes())
    complete = json.loads((folder / "complete.json").read_bytes())
    if not 0 < complete["step"] == complete["total"]:
        raise ValueError("V5 학습 완료 기록을 확인하세요.")
    revision = cfg["revision"]
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("기본 모델 리비전 오류")
    checksum = verify(folder, revision, data)
    base = ROOT / "var/buildwise-interior/llama-sft/base" / revision
    adapter = folder / "adapter"
    spec = json.loads((adapter / "adapter_config.json").read_bytes())
    if spec["revision"] != revision or spec["base_model_name_or_path"] != cfg["quantized_model"]:
        raise ValueError("어댑터의 기본 모델과 학습 기록이 다릅니다.")
    meta = {
        "model": "v5/pc-v5",
        "base": cfg["quantized_model"],
        "revision": revision,
        "adapter_sha256": checksum,
        "config_sha256": digest(adapter / "adapter_config.json"),
        "files": [{"file": name, "sha256": digest(base / name)} for name in BASE_FILES],
    }
    # Fixed names and timestamps. Never recurse into a run, cache or checkout.
    files = {name: (ROOT / name).read_bytes() for name in SOURCES}
    for name in WEIGHTS:
        files[f"pc-v5/adapter/{name}"] = (adapter / name).read_bytes()
    if hashlib.sha256(files["pc-v5/adapter/adapter_model.safetensors"]).hexdigest() != checksum:
        raise ValueError("묶는 중 어댑터가 변경됐습니다.")
    files["NOTICE.txt"] = NOTICE.encode()
    files["release.json"] = dumps(meta).encode()
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, blob in files.items():
            archive.writestr(zipfile.ZipInfo(name), blob)
    release = hashlib.sha256(buf.getbuffer()).hexdigest()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    path = OUTPUT / f"pc-v5-{release}.zip"
    if not path.exists():
        with path.open("xb") as out:
            out.write(buf.getbuffer())
    if digest(path) != release:
        raise ValueError("배포 파일 손상. 기존 파일을 보존합니다.")
    print(path)
    print(f"BUILDWISE_PC_RELEASE={release}")
    return path


def api(key, path, body=None):
    if not key or not key.isascii() or any(c.isspace() for c in key):
        raise ValueError("루트 .env의 RUNPOD_API_KEY를 확인하세요.")
    conn = HTTPSConnection("api.runpod.io", timeout=25)
    try:
        conn.request(
            "POST" if body else "GET",
            f"/v2/{path}",
            body=json.dumps(body) if body else None,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        )
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"Runpod HTTP {response.status} · API 키 및 Pod 권한을 확인하세요.")
        return json.load(response)
    finally:
        conn.close()


def select_pod(key, pod_id):
    if pod_id:
        if not re.fullmatch("[a-zA-Z0-9_-]+", pod_id):
            raise ValueError("RUNPOD_POD_ID 형식을 확인하세요.")
        pod = api(key, f"pods/{pod_id}")
    else:
        result = api(key, "pods")
        if len(result["pods"]) != 1 or (result.get("pagination") or {}).get("nextCursor"):
            raise ValueError("사용할 Pod의 RUNPOD_POD_ID를 루트 .env에 지정하세요.")
        pod = result["pods"][0]
    if not re.fullmatch("[a-zA-Z0-9_-]+", pod["id"]) or (pod_id and pod["id"] != pod_id):
        raise ValueError("Runpod 응답의 Pod 식별자를 확인하세요.")
    return pod


def ssh_command(pod, key, known, identity):
    mounts = pod.get("mounts") or {}
    if not any(
        mount.get("path") == "/workspace"
        for group in mounts.values()
        for mount in (group if isinstance(group, list) else [group])
        if isinstance(mount, dict)
    ):
        raise ValueError("Pod의 /workspace 영구 볼륨을 확인하세요.")
    direct = (pod.get("ssh") or {}).get("direct") or {}
    if not direct.get("host") or not direct.get("port") or direct.get("username") != "root":
        raise ValueError("Pod의 공개 IP와 22/tcp 직접 SSH 연결을 확인하세요.")
    host = ipaddress.ip_address(direct["host"])
    port = int(direct["port"])
    if not host.is_global or not 1 <= port <= 65535:
        raise ValueError("Pod SSH 주소 오류")
    # Obtain the host public key over authenticated TLS before uploading weights.
    result = api(
        key,
        f"pods/{pod['id']}/exec",
        {
            "command": ["cat", "/etc/ssh/ssh_host_ed25519_key.pub"],
            "timeoutSeconds": 10,
        },
    )
    parts = result["stdout"].split()
    if (
        result["exitCode"] != 0
        or result["timedOut"]
        or result["truncated"]
        or len(parts) < 2
        or parts[0] != "ssh-ed25519"
        or not re.fullmatch("[A-Za-z0-9+/]{68}={0,2}", parts[1])
    ):
        raise ValueError("Pod SSH 서버 공개 키를 확인할 수 없습니다.")
    address = str(host) if port == 22 else f"[{host}]:{port}"
    known.write_text(f"{address} ssh-ed25519 {parts[1]}\n", encoding="ascii")
    cmd = [
        "ssh",
        "-F",
        "none",
        "-p",
        str(port),
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        f'UserKnownHostsFile="{known.as_posix()}"',
        "-o",
        "PreferredAuthentications=publickey",
        "-o",
        "ForwardAgent=no",
        "-o",
        "ExitOnForwardFailure=yes",
        "-o",
        "ServerAliveInterval=30",
        "-o",
        "ConnectTimeout=15",
    ]
    if identity:
        cmd.extend(["-i", str(Path(identity).expanduser()), "-o", "IdentitiesOnly=yes"])
    return cmd, f"root@{host}"


# The volume retains only the verified ZIP and the base weights. Extract and
# install in a private, transient directory on the Pod's container disk.
REMOTE = dedent("""
    import hashlib, io, pathlib, subprocess, sys, tempfile, zipfile
    action, release = sys.argv[1:]
    store = pathlib.Path('/workspace/buildwise-pc')
    path = store / (release + '.zip')
    if action == 'deploy':
        blob = sys.stdin.buffer.read()
        if hashlib.sha256(blob).hexdigest() != release:
            sys.exit('Upload checksum mismatch')
        store.mkdir(mode=0o700, exist_ok=True)
        if not path.exists():
            with path.open('xb') as out:
                out.write(blob)
    blob = path.read_bytes()
    if hashlib.sha256(blob).hexdigest() != release:
        sys.exit('Stored ZIP checksum mismatch')
    print('Verified', release, flush=True)
    if action == 'connect':
        with tempfile.TemporaryDirectory() as tmp:
            with zipfile.ZipFile(io.BytesIO(blob)) as z:
                z.extractall(tmp)
            subprocess.run([sys.executable, '-B', 'scripts/rag_ml/pc_intent/runpod_worker.py', 'setup'],
                           cwd=tmp, check=True)
""")


def execute(action, config):
    key = config.get("RUNPOD_API_KEY", "").strip()
    pod = select_pod(key, config.get("RUNPOD_POD_ID"))
    print(pod["status"], pod["gpu"]["id"], pod["dataCenterId"], flush=True)
    if action == "status":
        return
    if action not in {"connect", "deploy"}:
        raise ValueError("지원하지 않는 작업")
    if pod["status"] != "RUNNING":
        raise ValueError("Pod가 실행 중이 아닙니다. 자동으로 시작하지 않습니다.")
    release = config.get("BUILDWISE_PC_RELEASE", "")
    if not re.fullmatch("[0-9a-f]{64}", release):
        raise ValueError("pack이 출력한 BUILDWISE_PC_RELEASE를 지정하세요.")
    payload = None
    if action == "deploy":
        path = OUTPUT / f"pc-v5-{release}.zip"
        if not path.is_file():
            raise ValueError(f"배포 파일이 없습니다. {path}")
        payload = path.read_bytes()
        if hashlib.sha256(payload).hexdigest() != release:
            raise ValueError("전송할 배포 파일의 SHA-256 불일치")
    with TemporaryDirectory() as tmp:
        cmd, host = ssh_command(pod, key, Path(tmp) / "known_hosts", config.get("RUNPOD_SSH_KEY"))
        if action == "connect":
            cmd.extend(["-tt", "-L", "127.0.0.1:18762:127.0.0.1:18762"])
        else:
            cmd.append("-T")
        cmd.extend([host, shlex.join(["python3", "-B", "-c", REMOTE, action, release])])
        env = {k: v for k, v in os.environ.items() if k not in ("RUNPOD_API_KEY", "OPENAI_API_KEY")}
        subprocess.run(cmd, input=payload, env=env, check=True)


def probe():
    """Send one synthetic purchase request through the actual backend client."""
    sys.path.insert(0, str(ROOT / "backend"))
    from blind import identify, local_env, plan_output

    expected = "v5/pc-v5"
    os.environ.update(local_env(expected))
    worker = identify(expected)
    plan = plan_output(["게임용 조립 PC 본체를 150만원 안에서 새로 맞추고 싶어요."])
    if identify(expected) != worker:
        raise ValueError("검사 중 모델이 변경됐습니다.")
    print(worker.model, worker.adapter_sha256, plan["intent"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["pack", "status", "deploy", "connect", "probe"])
    action = parser.parse_args().action
    if action == "pack":
        pack()
        return
    if action == "probe":
        probe()
        return
    from dotenv import dotenv_values

    config = dotenv_values(ROOT / ".env", interpolate=False, encoding="utf-8-sig")
    execute(action, {k: v for k, v in {**config, **os.environ}.items() if v})


if __name__ == "__main__":
    try:
        main()
    except (OSError, HTTPException, KeyError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc) if isinstance(exc, ValueError) else f"실행 실패 · {type(exc).__name__}")
