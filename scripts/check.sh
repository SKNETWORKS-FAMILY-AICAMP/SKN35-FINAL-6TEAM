#!/usr/bin/env bash
# 백엔드와 프론트엔드의 PR 전 전체 검사.
set -euo pipefail
cd "$(dirname "$0")/.."

backend=(uv run --directory backend --frozen)
if [[ "$(uname -sm)" == "Darwin x86_64" ]]; then
  # 잠긴 ONNX Runtime에는 CPython 3.14용 Intel macOS 휠이 없습니다.
  backend=(docker run --rm --mount "type=bind,source=$PWD,target=/workspace,readonly"
    --mount type=volume,source=buildwise-backend-uv-venv,target=/opt/buildwise
    --workdir /workspace/backend --env UV_PROJECT_ENVIRONMENT=/opt/buildwise/venv
    --env UV_CACHE_DIR=/opt/buildwise/uv-cache --env RUFF_CACHE_DIR=/tmp/ruff
    --env BUILDWISE_RAG_MODEL_CACHE=/opt/buildwise/rag-model-cache --env RUN_RAG_MODEL_TESTS
    --tmpfs /workspace/backend/.pytest_cache)
  model_cache_dir=${BUILDWISE_RAG_MODEL_CACHE:-"$PWD/backend/.cache/rag-model-cache"}
  if [[ -d "$model_cache_dir" ]]; then
    backend+=(--mount "type=bind,source=$(cd "$model_cache_dir" && pwd),target=/opt/buildwise/rag-model-cache,readonly")
  fi
  backend+=(ghcr.io/astral-sh/uv:0.13.7-python3.14-trixie-slim uv run --frozen)
fi
"${backend[@]}" ruff check .
"${backend[@]}" ruff format --check .
"${backend[@]}" pytest -q
npm --prefix frontend run lint
npm --prefix frontend run format:check
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
