#!/bin/bash
set -eu -o pipefail
umask 077
cd /workspace/pc12eval
export HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=4 TOKENIZERS_PARALLELISM=false
date -u
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
root=base
mkdir -p "$root"
if ! test -f "$root/model.safetensors"; then
  (curl --proto '=https' --proto-redir '=https' -fsSL --max-time 650 --retry 2 -o "$root/pretrained.part" "https://huggingface.co/unsloth/Meta-Llama-3.1-8B-Instruct-bnb-4bit/resolve/f15c379fb32bb402fa06a7ae9aecb1febf4b79ec/model.safetensors" && mv "$root/pretrained.part" "$root/model.safetensors") &
  download=$!
fi
python -m venv --system-site-packages /tmp/bw12env
source /tmp/bw12env/bin/activate
python -m pip install --disable-pip-version-check --no-cache-dir --quiet transformers==4.55.4 peft==0.17.1 bitsandbytes==0.47.0 accelerate==1.10.1 safetensors==0.6.2 tokenizers==0.21.4 huggingface-hub==0.36.2
python - <<'PY'
from importlib.metadata import version
import torch
print("CUDA",torch.__version__,torch.version.cuda,torch.cuda.get_device_name())
assert torch.__version__.split('+')[0]=='2.8.0' and torch.version.cuda=='12.8' and torch.cuda.is_bf16_supported()
for name in ['transformers','bitsandbytes','accelerate','peft','safetensors','tokenizers','huggingface-hub']:
 print(name,version(name))
PY
if test -n "${download:-}";then wait "$download";fi
sha256sum --check --quiet SHA256SUMS
echo INPUTS_CONFIRMED
python -B pod_eval.py
test "$(find results -type f -name '*.json' | wc -l)" -eq 40
sha256sum results/*.json > results.sha256
echo OUTPUTS_VERIFIED
