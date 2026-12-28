#!/usr/bin/env bash
set -Eeuo pipefail

commit=${1:?배포할 main 커밋 SHA가 필요합니다}
frontend_dist=${2:?프론트 빌드 경로가 필요합니다}
repo=/home/ubuntu/SKN35-FINAL-6TEAM
web_root=/var/www/buildwise
service=buildwise.service
rag_cache="$repo/backend/.cache"
rag_index="$rag_cache/qdrant-interior"
rag_models="$rag_cache/rag-model-cache"
pc_vectors="$rag_models/pc-consultation-dpr-v1.npz"
rag_stage=
next_rag_index=
next_pc_vectors=
export PATH="$HOME/.local/bin:$PATH"

[[ $commit =~ ^[0-9a-f]{40}$ ]]
test -s "$frontend_dist/index.html"
cd "$repo"
exec 9>"$repo/.git/buildwise-deploy.lock"
flock 9
check_main() {
    GIT_TERMINAL_PROMPT=0 git fetch --no-tags https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM.git refs/heads/main
    if [[ $(git rev-parse FETCH_HEAD) != "$commit" ]]; then
        echo '더 최근 main 커밋이 있어 이 배포를 건너뜁니다.'
        exit 0
    fi
}
check_main
tracked_changes=$(git status --porcelain --untracked-files=no)
if [[ -n $tracked_changes ]]; then
    echo 'EC2 작업 트리에 수정된 추적 파일이 있습니다.' >&2
    exit 1
fi
previous=$(git rev-parse HEAD)
command -v uv > /dev/null
test ! -L "$web_root"
test -s "$web_root/index.html"

sync_backend() {
    UV_PROJECT_ENVIRONMENT="$repo/.venv" uv sync --directory "$repo/backend" --frozen
}

prepare_rag() {
    local python="$repo/.venv/bin/python"
    local fingerprint
    mkdir -p "$rag_models"
    rag_stage=$(mktemp -d "$rag_cache/.buildwise-rag-stage.XXXXXXXX")
    # Prepare vectors from the approved revision while the previous service is still running.
    git archive "$commit" backend data | tar -xf - -C "$rag_stage"
    if ! cmp -s "$repo/backend/.python-version" "$rag_stage/backend/.python-version" ||
        ! cmp -s "$repo/backend/uv.lock" "$rag_stage/backend/uv.lock" ||
        ! cmp -s "$repo/backend/pyproject.toml" "$rag_stage/backend/pyproject.toml"; then
        UV_PROJECT_ENVIRONMENT="$rag_stage/.venv" uv sync --directory "$rag_stage/backend" --frozen
        python="$rag_stage/.venv/bin/python"
    fi
    fingerprint=$(cd "$rag_stage/backend" && "$python" -c \
        'from app.domains.interior.consultation.retrieval import index_fingerprint; print(index_fingerprint())')
    if [[ ! -s "$rag_index/meta.json" || ! -r "$rag_index/.buildwise-rag-fingerprint" ||
        $(<"$rag_index/.buildwise-rag-fingerprint") != "$fingerprint" ]]; then
        next_rag_index="$rag_stage/interior"
        (
            cd "$rag_stage/backend"
            "$python" -m app.domains.interior.consultation index --fetch-model --expanded \
                --index-path "$next_rag_index" --model-cache "$rag_models"
            "$python" - "$next_rag_index" "$rag_models" <<'PY'
import sys
from pathlib import Path
from app.domains.interior.consultation.retrieval import open_retriever

with open_retriever(Path(sys.argv[1]), Path(sys.argv[2])) as retriever:
    if retriever.mode != "hybrid":
        raise RuntimeError("가구 RAG 임베딩을 열 수 없습니다.")
PY
        )
        printf '%s\n' "$fingerprint" > "$next_rag_index/.buildwise-rag-fingerprint"
    else
        echo '가구 RAG 자료와 모델에 변경이 없어 기존 색인을 사용합니다.'
    fi

    next_pc_vectors="$rag_stage/pc-vectors.npz"
    if [[ -f $pc_vectors ]]; then
        ln -- "$pc_vectors" "$next_pc_vectors"
    fi
    (
        cd "$rag_stage/backend"
        export BUILDWISE_RAG_MODEL_CACHE="$rag_models"
        "$python" - "$next_pc_vectors" <<'PY'
import sys
from pathlib import Path
from app.domains.hardware.pc_consultation.advisor import prepare_document_vectors

prepare_document_vectors(Path(sys.argv[1]))
PY
    )
    if [[ $next_pc_vectors -ef $pc_vectors ]]; then
        echo 'PC RAG 자료와 모델에 변경이 없어 기존 문서 벡터를 사용합니다.'
        next_pc_vectors=
    fi
}

publish_rag_asset() {
    local next=$1 live=$2 prior=$3
    [[ -n $next ]] || return 0
    if [[ -e $live || -L $live ]]; then
        mv -T -- "$live" "$prior"
    fi
    mv -T -- "$next" "$live"
}

restore_rag_asset() {
    local next=$1 live=$2 prior=$3
    [[ -n $next ]] || return 0
    if [[ ! -e $next && ( -e $live || -L $live ) ]]; then
        mv -T -- "$live" "$next" || return
    fi
    if [[ -e $prior || -L $prior ]]; then
        mv -T -- "$prior" "$live" || return
    fi
}

wait_for_backend() {
    for attempt in {1..20}; do
        if curl -fsS --max-time 3 http://127.0.0.1:8000/api/health 2>/dev/null |
            python3 -c 'import json, sys; h = json.load(sys.stdin); sys.exit(h.get("status") != "ok" or h.get("database") != "ok")' 2>/dev/null; then
            return 0
        fi
        sleep 2
    done
    echo '백엔드 또는 RDS 상태 확인에 실패했습니다.' >&2
    return 1
}

stage=$(sudo -n mktemp -d /var/www/.buildwise-stage.XXXXXXXX)
backup=
backend_changed=false

finish() {
    result=$?
    trap - EXIT
    if (( result != 0 )); then
        if [[ -n $backup && -s $backup/index.html ]]; then
            if [[ -e $web_root ]]; then
                sudo -n mv -T -- "$web_root" "$stage" || echo '새 정적 파일 이동 실패' >&2
            fi
            sudo -n mv -T -- "$backup" "$web_root" ||
                echo "이전 프론트 복구 실패. 백업 위치 $backup" >&2
        elif [[ -n $backup ]]; then
            sudo -n rmdir -- "$backup" || true
        fi
        if $backend_changed; then
            (sudo -n systemctl stop "$service" &&
                { restore_rag_asset "$next_rag_index" "$rag_index" "$rag_stage/previous-interior" ||
                    echo "이전 가구 색인 복구 실패. 백업 위치 $rag_stage" >&2; } &&
                { restore_rag_asset "$next_pc_vectors" "$pc_vectors" "$rag_stage/previous-pc.npz" ||
                    echo "이전 PC 벡터 복구 실패. 백업 위치 $rag_stage" >&2; } &&
                git checkout --detach --no-overwrite-ignore "$previous" &&
                sync_backend && sudo -n systemctl start "$service" && wait_for_backend) ||
                echo "이전 백엔드 복구 실패. 이전 커밋 $previous" >&2
        fi
    elif [[ -n $backup ]]; then
        sudo -n rm -rf -- "$backup" || echo "이전 빌드 정리 실패 $backup" >&2
    fi
    if [[ -n $rag_stage ]] &&
        { (( result == 0 )) ||
          [[ ! -e $rag_stage/previous-interior && ! -L $rag_stage/previous-interior &&
             ! -e $rag_stage/previous-pc.npz && ! -L $rag_stage/previous-pc.npz ]]; }; then
        rm -rf -- "$rag_stage" || echo "임시 색인 정리 실패 $rag_stage" >&2
    fi
    sudo -n rm -rf -- "$stage" || echo "임시 빌드 정리 실패 $stage" >&2
    exit "$result"
}
trap finish EXIT
trap 'exit 1' HUP INT TERM

sudo -n chmod 0755 "$stage"
sudo -n rsync -a --safe-links --exclude='/.buildwise-commit' -- "$frontend_dist/" "$stage/"
printf '%s\n' "$commit" | sudo -n tee "$stage/.buildwise-commit" > /dev/null
sudo -n systemctl is-active --quiet nginx.service
prepare_rag
check_main
backend_changed=true
sudo -n systemctl stop "$service"
git checkout --detach --no-overwrite-ignore "$commit"
sync_backend
publish_rag_asset "$next_rag_index" "$rag_index" "$rag_stage/previous-interior"
publish_rag_asset "$next_pc_vectors" "$pc_vectors" "$rag_stage/previous-pc.npz"
sudo -n systemctl start "$service"
wait_for_backend

backup=$(sudo -n mktemp -d /var/www/.buildwise-backup.XXXXXXXX)
sudo -n mv -T -- "$web_root" "$backup"
sudo -n mv -T -- "$stage" "$web_root"
cmp "$frontend_dist/index.html" "$web_root/index.html"
echo "EC2 배포 완료 $commit"
