#!/usr/bin/env bash
set -Eeuo pipefail

commit=${1:?배포할 main 커밋 SHA가 필요합니다}
frontend_dist=${2:?프론트 빌드 경로가 필요합니다}
repo=/home/ubuntu/SKN35-FINAL-6TEAM
web_root=/var/www/buildwise
service=buildwise.service
export PATH="$HOME/.local/bin:$PATH"

[[ $commit =~ ^[0-9a-f]{40}$ ]]
test -s "$frontend_dist/index.html"
cd "$repo"
exec 9>"$repo/.git/buildwise-deploy.lock"
flock 9
GIT_TERMINAL_PROMPT=0 git fetch --no-tags https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM.git refs/heads/main
if [[ $(git rev-parse FETCH_HEAD) != "$commit" ]]; then
    echo '더 최근 main 커밋이 있어 이 배포를 건너뜁니다.'
    exit 0
fi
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
                git checkout --detach --no-overwrite-ignore "$previous" &&
                sync_backend && sudo -n systemctl start "$service" && wait_for_backend) ||
                echo "이전 백엔드 복구 실패. 이전 커밋 $previous" >&2
        fi
    elif [[ -n $backup ]]; then
        sudo -n rm -rf -- "$backup" || echo "이전 빌드 정리 실패 $backup" >&2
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
backend_changed=true
sudo -n systemctl stop "$service"
git checkout --detach --no-overwrite-ignore "$commit"
sync_backend
sudo -n systemctl start "$service"
wait_for_backend

backup=$(sudo -n mktemp -d /var/www/.buildwise-backup.XXXXXXXX)
sudo -n mv -T -- "$web_root" "$backup"
sudo -n mv -T -- "$stage" "$web_root"
cmp "$frontend_dist/index.html" "$web_root/index.html"
echo "EC2 배포 완료 $commit"
