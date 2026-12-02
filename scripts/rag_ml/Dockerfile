# Isolated Python 3.12 container for ONNX live RAG benchmarking & Sentence-Transformers fine-tuning.
# Build with --build-arg INSTALL_TORCH=1 to include the training dependencies.
# To run the offline benchmark from the repo root with a prefetched model cache:
#   docker build -t buildwise-rag-ml scripts/rag_ml
#   docker run --rm --network none -e PYTHONPATH=/workspace/backend \
#     -v "$PWD/backend/app:/workspace/backend/app:ro" -v "$PWD/data:/workspace/data:ro" \
#     -v "$PWD/backend/.cache:/cache" buildwise-rag-ml python -m app.rag.live_model_benchmark \
#     --local-files-only --cache-dir /cache/rag-model-cache --output /cache/new-benchmark.json
FROM python:3.12-slim

ARG INSTALL_TORCH=0

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN pip install --no-cache-dir \
    "onnxruntime==1.23.2" \
    "fastembed==0.9.1" \
    "qdrant-client==1.20.0" \
    "pydantic==2.11.7" \
    "pydantic-settings==2.10.1" \
    "numpy==2.2.6" \
    "huggingface-hub==0.34.4"

RUN if [ "$INSTALL_TORCH" = "1" ]; then \
      pip install --no-cache-dir \
        "torch==2.6.0" --index-url https://download.pytorch.org/whl/cpu && \
      pip install --no-cache-dir \
        "sentence-transformers==3.4.1" \
        "transformers==4.49.0" \
        "peft==0.14.0" \
        "onnx==1.17.0"; \
    fi

WORKDIR /workspace
