#!/usr/bin/env bash
# VoxCPM2 LoRA 미세조정 한 회차와 체크포인트별 개발용 평가(파드 안).
# podspec.py job --script voice-tts/train/pod_train.sh 가 감시와 파일 창구를 띄우고 voice-tts 를 받은 뒤 이 파일을 돌린다.
# 회차 설정은 파드 환경변수로 준다(괄호 안은 기본값).
#   RUN(r32-30m) TARGET(train_30m 또는 train_3h) LORA_R(32) LORA_ALPHA(LORA_R) LR(1e-4) EPOCHS(3)
#   BATCH(2) ACCUM(8) EVAL_ENGINE(voxcpm2)
# 진행은 /workspace/out/status.jsonl, 로그는 /workspace/out/logs/. 결과 묶음은 /workspace/out/pack/ 과 DONE(실패해도 남긴다).
# 가중치와 합성 음성은 노트북의 저장소 밖 폴더로만 받는다(KSS 는 비상업, 같은 조건 공유).
set -u
W=/workspace
R=$W/repo
O=$W/out
L=$O/logs
D=$W/data
RUN=${RUN:-r32-30m}
TARGET=${TARGET:-train_30m}
LORA_R=${LORA_R:-32}
LORA_ALPHA=${LORA_ALPHA:-$LORA_R}
LR=${LR:-1e-4}
EPOCHS=${EPOCHS:-3}
BATCH=${BATCH:-2}
ACCUM=${ACCUM:-8}
EVAL_ENGINE=${EVAL_ENGINE:-voxcpm2}
RUN_DIR=$O/runs/$RUN
mkdir -p "$L" "$O/synth" "$D" "$RUN_DIR"
export HF_HOME=$W/hf UV_CACHE_DIR=$W/uv-cache UV_LINK_MODE=copy PYTHONUNBUFFERED=1
# asr 와 vox 환경이 같은 캐시에서 torch 를 동시에 받는다. 느린 파드에서는 앞쪽 내려받기가 기본 대기 5분을 넘겨
# 뒤쪽이 잠금을 못 얻고 실패했다(2026-12-18 L40 커뮤니티, vCPU 9). 대기를 30분으로 늘린다.
export UV_LOCK_TIMEOUT=1800
export PATH="$HOME/.local/bin:$PATH"
cd "$R" || exit 1

TORCH=(torch==2.8.0 torchaudio==2.8.0)
# 학습 스크립트는 설치하는 voxcpm 2.0.3 과 같은 태그(19b6bf7)의 파일을 받아 해시를 맞춘다.
TRAIN_URL=https://raw.githubusercontent.com/OpenBMB/VoxCPM/19b6bf7590025418821a86dcb817504e0ad7e5df/scripts/train_voxcpm_finetune.py
TRAIN_SHA=527741fa74865fc4d004bae9b800bf92bf1903682a0fab23ddd646f44b2f11cf
# 겨루기(2026-12-08)에서 쓴 VoxCPM2 스냅숏. 학습과 평가가 같은 바탕 모델을 보게 고정한다.
MODEL_REV=7936080b41163874f38610f46f438e2c0757f9fd

note() { printf '{"t":"%s","step":"%s","state":"%s"}\n' "$(date -u +%FT%TZ)" "$1" "$2" >> "$O/status.jsonl"; }
extend() { echo $(($(date +%s) + $1)) > "$W/.deadline.tmp" && mv "$W/.deadline.tmp" "$W/.deadline"; }
py() { "$W/venv/$1/bin/python" "${@:2}"; }
make_venv() {  # 이름 패키지...
  uv venv -q --python "$(command -v python3)" "$W/venv/$1" >> "$L/setup.log" 2>&1 &&
    uv pip install -q --python "$W/venv/$1/bin/python" "${@:2}" >> "$L/setup-$1.log" 2>&1 &&
    uv pip freeze --python "$W/venv/$1/bin/python" > "$L/pip-$1.txt" 2>&1
}
# 어느 단계에서 끝나든 로그와 결과를 묶고 DONE 을 남긴다. 수신 프로그램(transfer.py follow)이 받은 뒤
# 종료를 요청하므로, 설치나 학습이 실패해도 파드가 기한까지 빈 채로 남지 않는다.
pack_up() {
  note pack start
  mkdir -p "$O/pack"
  (cd "$O" && tar -cf "pack/run-$RUN.tar" --exclude=optimizer.pth --exclude=scheduler.pth --exclude=latest \
    --exclude=step_0000000 --exclude="${LAST_DUP:-none}" $(ls -d runs asr reference.json status.jsonl logs 2>/dev/null) \
    $(ls -d synth/*/meta.jsonl synth/*/settings.json 2>/dev/null))
  for dir in "$O"/synth/lora-*/; do
    [ -d "$dir/wav" ] || continue
    label=$(basename "$dir")
    tar -cf "$O/pack/wav-$label.tar" -C "$O/synth" "$label/wav"
  done
  (cd "$O/pack" && sha256sum ./*.tar > SHA256SUMS)
  note pack ok
  date -u +%FT%TZ > "$O/DONE"
  extend 2400
}
trap pack_up EXIT

extend 2700
note setup start
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader > "$L/gpu.txt" 2>&1
python3 --version > "$L/python.txt" 2>&1
df -h "$W" > "$L/disk.txt" 2>&1
python3 -m pip install -q uv > "$L/setup.log" 2>&1 || python3 -m pip install -q --break-system-packages uv >> "$L/setup.log" 2>&1
command -v uv >> "$L/setup.log" 2>&1 || { note uv fail; exit 1; }
({ apt-get update -q && DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends ffmpeg; } \
  > "$L/apt.log" 2>&1 && note apt ok || note apt fail) &
make_venv base huggingface_hub pyarrow soundfile numpy scipy && note venv-base ok || { note venv-base fail; exit 1; }
(py base voice-tts/data/prep_kss.py --out "$D/kss" --groups "heldout,reference_candidates,centroid,$TARGET" \
  > "$L/prep_kss.log" 2>&1 && note prep-kss ok || note prep-kss fail) &
(make_venv asr "${TORCH[@]}" transformers==4.57.3 accelerate numpy scipy && note venv-asr ok || note venv-asr fail) &
(make_venv vox "${TORCH[@]}" "torchcodec==0.7.*" voxcpm==2.0.3 numpy scipy && note venv-vox ok || note venv-vox fail) &
(python3 -c 'import sys, urllib.request as u; u.urlretrieve(sys.argv[1], sys.argv[2])' "$TRAIN_URL" "$W/train_voxcpm_finetune.py" \
  && [ "$(sha256sum "$W/train_voxcpm_finetune.py" | cut -c1-64)" = "$TRAIN_SHA" ] \
  && note train-script ok || note train-script fail) &
wait
if grep -q '"state":"fail"' "$O/status.jsonl"; then note setup fail; exit 1; fi
note setup done

extend 2700
note model start
VOXCPM2_PATH=$(py vox -c 'import sys; from huggingface_hub import snapshot_download as s; print(s("openbmb/VoxCPM2", revision=sys.argv[1]))' \
  "$MODEL_REV" 2>> "$L/model.log")
if [ -d "${VOXCPM2_PATH:-/nonexistent}" ]; then note model ok; else note model fail; exit 1; fi
export VOXCPM2_PATH

note reference start
py asr voice-tts/bakeoff/pick_reference.py --kss "$D/kss" --out "$D/reference.json" > "$L/reference.log" 2>&1 \
  && note reference ok || { note reference fail; exit 1; }
cp "$D/reference.json" "$O/reference.json"

note manifest start
py base voice-tts/train/build_manifest.py --kss "$D/kss" --target "$TARGET" --out "$D/$TARGET" > "$L/manifest.log" 2>&1 \
  && note manifest ok || { note manifest fail; exit 1; }
cp "$D/$TARGET/stats.json" "$RUN_DIR/manifest-stats.json"
SAMPLES=$(py base -c 'import json, sys; print(json.load(open(sys.argv[1]))["samples"])' "$D/$TARGET/stats.json")
PER_EPOCH=$(((SAMPLES + BATCH * ACCUM - 1) / (BATCH * ACCUM)))
STEPS=$((PER_EPOCH * EPOCHS))
WARMUP=$((STEPS / 10))
LAST_DUP=$(printf 'step_%07d' $((STEPS - 1)))  # 마지막 직전 저장은 마지막과 같아서 평가하지 않는다
# PyYAML 은 1e-4 처럼 점이 없는 지수 표기를 글자로 읽는다. 학습기의 AdamW 가 글자를 받아 멈췄다(2026-12-18). 소수로 적는다.
LR_DEC=$(python3 -c 'import sys; s = f"{float(sys.argv[1]):.12f}".rstrip("0"); print(s + "0" if s.endswith(".") else s)' "$LR") \
  || { note config fail; exit 1; }

cat > "$RUN_DIR/config.yaml" <<EOF
pretrained_path: $VOXCPM2_PATH
train_manifest: $D/$TARGET/train.jsonl
val_manifest: ""
sample_rate: 16000
out_sample_rate: 48000
batch_size: $BATCH
grad_accum_steps: $ACCUM
num_workers: 4
num_iters: $STEPS
log_interval: 5
valid_interval: 100000000
save_interval: $PER_EPOCH
learning_rate: $LR_DEC
weight_decay: 0.01
warmup_steps: $WARMUP
max_steps: $STEPS
max_batch_tokens: 8192
max_grad_norm: 1.0
save_path: $RUN_DIR/ckpt
tensorboard: $RUN_DIR/tb
lambdas:
  loss/diff: 1.0
  loss/stop: 1.0
lora:
  enable_lm: true
  enable_dit: true
  enable_proj: false
  r: $LORA_R
  alpha: $LORA_ALPHA
  dropout: 0.0
EOF
printf '{"run":"%s","target":"%s","samples":%s,"per_epoch":%s,"steps":%s,"model_rev":"%s","train_sha256":"%s"}\n' \
  "$RUN" "$TARGET" "$SAMPLES" "$PER_EPOCH" "$STEPS" "$MODEL_REV" "$TRAIN_SHA" > "$RUN_DIR/run.json"
# 학습기가 읽는 그대로(PyYAML) 다시 읽어 숫자 칸이 숫자인지 본다. GPU 학습을 시작하기 전에 멈추려는 것이다.
py vox -c '
import sys, yaml
c = yaml.safe_load(open(sys.argv[1], encoding="utf-8"))
floats = ["learning_rate", "weight_decay", "max_grad_norm"]
ints = ["sample_rate", "batch_size", "grad_accum_steps", "num_iters", "save_interval", "warmup_steps", "max_steps"]
bad = [k for k in floats if not isinstance(c[k], float)] + [k for k in ints if not isinstance(c[k], int)]
bad += ["lora." + k for k in ("r", "alpha") if not isinstance(c["lora"][k], (int, float))]
print(c["learning_rate"], c["num_iters"], c["lora"])
sys.exit("숫자가 아닌 칸: " + ", ".join(bad) if bad else 0)
' "$RUN_DIR/config.yaml" > "$L/config.log" 2>&1 && note config ok || { note config fail; exit 1; }

extend $((STEPS * 30 + 1800))
note train start
TRAIN_START=$(date +%s)
py vox "$W/train_voxcpm_finetune.py" --config_path "$RUN_DIR/config.yaml" > "$L/train-$RUN.log" 2>&1 \
  && note train ok || note train fail
echo "{\"train_seconds\":$(($(date +%s) - TRAIN_START))}" > "$RUN_DIR/train-time.json"

labels=""
for ck in "$RUN_DIR"/ckpt/step_*; do
  [ -f "$ck/lora_config.json" ] || continue
  step=$(basename "$ck")
  [ "$step" = step_0000000 ] && continue
  [ "$step" = "$LAST_DUP" ] && continue
  label="lora-$RUN-$((10#${step#step_}))"
  extend 3300
  note "eval-$label" start
  py vox voice-tts/bakeoff/run.py --engine "$EVAL_ENGINE" --label "$label" --lora "$ck" --out "$O/synth" \
    --reference "$D/reference.json" --kss-texts "$D/kss/texts.jsonl" --sets dev,kss --dev-seeds 1 \
    --max-minutes 20 > "$L/synth-$label.log" 2>&1 && note "eval-$label" ok || note "eval-$label" fail
  labels="$labels${labels:+,}$label"
done

if [ -n "$labels" ]; then
  extend 3600
  note asr start
  py asr voice-tts/eval/transcribe.py --synth "$O/synth" --kss "$D/kss" --reference "$D/reference.json" \
    --out "$O/asr" --labels "$labels" > "$L/asr.log" 2>&1 && note asr ok || note asr fail
fi
# 묶음과 DONE 은 끝날 때 pack_up 이 만든다(trap)
