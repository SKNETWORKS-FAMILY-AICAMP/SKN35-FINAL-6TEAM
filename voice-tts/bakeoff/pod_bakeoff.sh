#!/usr/bin/env bash
# 복제만으로 겨루기(파드 안). podspec.py job 이 감시와 파일 창구를 띄우고 voice-tts 를 받은 뒤 이 파일을 돌린다.
# 진행은 /workspace/out/status.jsonl, 로그는 /workspace/out/logs/ 에 남는다(파일 창구로 읽을 수 있다).
# 단계마다 감시 시각을 뒤로 민다. 어느 단계가 멈추면 그 시각에 파드가 스스로 지워진다.
# 노트북이 in/ 으로 올리는 것: qa_trunc.jsonl, marin.tar. 다 올린 뒤 <이름>.sha256 을 올려 끝났음을 알린다.
set -u
W=/workspace
R=$W/repo
O=$W/out
L=$O/logs
D=$W/data
mkdir -p "$L" "$O/in" "$O/synth" "$D"
export HF_HOME=$W/hf UV_CACHE_DIR=$W/uv-cache UV_LINK_MODE=copy PYTHONUNBUFFERED=1
export PATH="$HOME/.local/bin:$PATH"
cd "$R" || exit 1

# PyPI 의 torch 2.8.0 은 CUDA 12.8 판이다. 최신판은 CUDA 13 이라 호스트 드라이버와 어긋날 수 있다.
TORCH=(torch==2.8.0 torchaudio==2.8.0)

note() { printf '{"t":"%s","step":"%s","state":"%s"}\n' "$(date -u +%FT%TZ)" "$1" "$2" >> "$O/status.jsonl"; }
extend() { echo $(($(date +%s) + $1)) > "$W/.deadline.tmp" && mv "$W/.deadline.tmp" "$W/.deadline"; }
py() { "$W/venv/$1/bin/python" "${@:2}"; }
make_venv() {  # 이름 패키지...
  uv venv -q --python "$(command -v python3)" "$W/venv/$1" >> "$L/setup.log" 2>&1 &&
    uv pip install -q --python "$W/venv/$1/bin/python" "${@:2}" >> "$L/setup-$1.log" 2>&1 &&
    uv pip freeze --python "$W/venv/$1/bin/python" > "$L/pip-$1.txt" 2>&1
}
await_input() {  # 이름 기다릴_초. <이름>.sha256 이 오고 그 값이 파일과 맞아야 끝난 것으로 본다
  local name=$1 left=$2
  while [ "$left" -gt 0 ]; do
    if [ -s "$O/in/$name.sha256" ] &&
      [ "$(sha256sum "$O/in/$name" 2>/dev/null | cut -c1-64)" = "$(head -c 64 "$O/in/$name.sha256")" ]; then
      return 0
    fi
    sleep 10
    left=$((left - 10))
  done
  return 1
}

if [ "${RESUME:-0}" = 1 ]; then
  # 다시 돌릴 때: 설치와 기준 음성은 그대로 두고 합성부터. 이미 만든 WAV 는 run.py 가 건너뛴다.
  note resume start
else
extend 2700
note setup start
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader > "$L/gpu.txt" 2>&1
python3 --version > "$L/python.txt" 2>&1
df -h "$W" > "$L/disk.txt" 2>&1
python3 -m pip install -q uv > "$L/setup.log" 2>&1 || python3 -m pip install -q --break-system-packages uv >> "$L/setup.log" 2>&1
command -v uv >> "$L/setup.log" 2>&1 || { note uv fail; exit 1; }
({ apt-get update -q && DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends ffmpeg sox; } \
  > "$L/apt.log" 2>&1 && note apt ok || note apt fail) &
make_venv base huggingface_hub pyarrow soundfile numpy scipy && note venv-base ok || note venv-base fail
(py base voice-tts/data/prep_kss.py --out "$D/kss" > "$L/prep_kss.log" 2>&1 && note prep-kss ok || note prep-kss fail) &
(make_venv asr "${TORCH[@]}" transformers==4.57.3 accelerate numpy scipy && note venv-asr ok || note venv-asr fail) &
(make_venv vox "${TORCH[@]}" "torchcodec==0.7.*" voxcpm numpy scipy && note venv-vox ok || note venv-vox fail) &
(make_venv qwen "${TORCH[@]}" qwen-tts numpy scipy && note venv-qwen ok || note venv-qwen fail) &
wait
note setup done

extend 2700
note reference start
py asr voice-tts/bakeoff/pick_reference.py --kss "$D/kss" --out "$D/reference.json" > "$L/reference.log" 2>&1 \
  && note reference ok || { note reference fail; exit 1; }
cp "$D/reference.json" "$O/reference.json"
fi

if await_input qa_trunc.jsonl 600; then
  note qa-input ok
else
  note qa-input missing
  mv "$O/in/qa_trunc.jsonl" "$O/in/qa_trunc.partial" 2>/dev/null
fi

pack_wav() {  # 라벨. 그 모델의 WAV 를 바로 묶는다. <묶음>.sha256 이 생기면 노트북(transfer.py follow)이 받아 간다
  [ -d "$O/synth/$1/wav" ] || return 0
  mkdir -p "$O/pack"
  tar -cf "$O/pack/wav-$1.tar.part" -C "$O/synth" "$1/wav" &&
    mv "$O/pack/wav-$1.tar.part" "$O/pack/wav-$1.tar" &&
    (cd "$O/pack" && sha256sum "wav-$1.tar" > "wav-$1.tar.sha256") &&
    note "pack-$1" ok || note "pack-$1" fail
}

run_engine() {  # 분 venv 엔진 라벨 [추가 인자...]. 분은 합성 상한이고, 감시 시각은 모델을 올릴 시간까지 15분 더 민다
  extend $((($1 + 15) * 60))
  note "synth-$4" start
  py "$2" voice-tts/bakeoff/run.py --engine "$3" --label "$4" --out "$O/synth" --reference "$D/reference.json" \
    --kss-texts "$D/kss/texts.jsonl" --qa "$O/in/qa_trunc.jsonl" --max-minutes "$1" "${@:5}" > "$L/synth-$4.log" 2>&1 \
    && note "synth-$4" ok || note "synth-$4" fail
  pack_wav "$4"
}
# 12-08 회차에서 qwen-1.7b 가 40분 상한에 걸려 596개 가운데 535개만 만들었다. 모델마다 상한을 넉넉히 둔다.
run_engine 45 vox voxcpm2 voxcpm2
run_engine 60 qwen qwen-1.7b qwen-1.7b
run_engine 45 vox voxcpm2-ultimate voxcpm2-ultimate
run_engine 50 qwen qwen-0.6b qwen-0.6b
run_engine 15 vox voxcpm2 voxcpm2-style --sets dev \
  --style "friendly, calm customer service tone, clear and natural pace"

extend 2700
if await_input marin.tar 900 && tar -xf "$O/in/marin.tar" -C "$O/synth"; then note marin ok; else note marin missing; fi

extend 3600
note asr start
py asr voice-tts/eval/transcribe.py --synth "$O/synth" --kss "$D/kss" --reference "$D/reference.json" \
  --out "$O/asr" > "$L/asr.log" 2>&1 && note asr ok || note asr fail

note pack start
mkdir -p "$O/pack"
(cd "$O" && tar -cf pack/results.tar asr reference.json status.jsonl logs synth/*/meta.jsonl synth/*/settings.json)
for dir in "$O"/synth/*/; do
  label=$(basename "$dir")
  [ "$label" = marin ] && continue
  [ -s "$O/pack/wav-$label.tar.sha256" ] || pack_wav "$label"
done
py base - "$D/reference.json" voice-tts/data/kss_splits.json > "$O/pack/kss-files.txt" <<'PY'
import json
import sys

reference = json.load(open(sys.argv[1]))
ids = set(json.load(open(sys.argv[2]))["heldout"]) | {reference["id"]} | {r["id"] for r in reference["top5"]}
print("reference.json")
print("kss/texts.jsonl")
for i in sorted(ids):
    print(f"kss/wav/{i:05d}.wav")
PY
tar -cf "$O/pack/kss.tar" -C "$D" -T "$O/pack/kss-files.txt"
(cd "$O/pack" && sha256sum ./*.tar > SHA256SUMS)
note pack ok
date -u +%FT%TZ > "$O/DONE"
# 모델별 WAV 는 합성이 끝날 때마다 노트북이 받아 갔다. 남은 묶음을 받을 시간 60분.
# 다 받으면 노트북의 transfer.py follow --close-when-done 이 종료를 요청한다. 못 받아도 이 시각에 파드가 지워진다.
extend 3600
