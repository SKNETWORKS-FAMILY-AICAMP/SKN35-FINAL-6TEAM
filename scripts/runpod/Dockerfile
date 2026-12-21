# Linux x86_64 only. The b13065 CUDA binary needs glibc >= 2.38.
FROM ubuntu:24.04@sha256:2cdbdced2e493da98397988c0b9d4da21e8d4e4294a9bda51ee17d2df95e246a AS llama-libs
FROM pytorch/pytorch:2.8.0-cuda12.8-cudnn9-runtime@sha256:417bd75df6365104c283ea4c1651fb3530d9eb5a4c2fafa51943cff2a94e6385 AS runtime
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
RUN python -m pip install --no-cache-dir --disable-pip-version-check \
    runpod==2.5.0 transformers==4.55.4 peft==0.17.1 bitsandbytes==0.47.0 \
    accelerate==1.10.1 safetensors==0.6.2 tokenizers==0.21.4 huggingface-hub==0.36.2 \
    && python -m pip check

# Keep PyTorch on its original Ubuntu userland. Use the newer loader for llama.cpp only.
COPY --from=llama-libs /usr/lib/x86_64-linux-gnu/ /opt/llama-libs/
COPY --from=assets /checksums.txt /app/checksums.txt
RUN --mount=from=assets,source=/llama.tar.gz,target=/app/llama.tar.gz \
    grep '  llama.tar.gz$' checksums.txt | sha256sum -c - && tar -xzf llama.tar.gz

FROM runtime
COPY --link --from=assets /base/ /workspace/buildwise-pc/base/
COPY --link --from=assets /qwen.gguf /app/qwen.gguf
COPY --link --from=assets /pc-v5.zip /app/pc-v5.zip
RUN ln -s /workspace/buildwise-pc/base base && grep -v '  llama.tar.gz$' checksums.txt | sha256sum -c - \
    && python -m zipfile -e pc-v5.zip . \
    && python -c 'import runpod, peft, bitsandbytes; from transformers import StaticCache'
COPY worker.py .
RUN python -c 'from worker import LLAMA; import subprocess; subprocess.run([*LLAMA, "--version"], check=True)'
CMD ["python", "-u", "worker.py"]
