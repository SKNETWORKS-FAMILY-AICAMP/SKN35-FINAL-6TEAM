#!/usr/bin/env bash
set -euo pipefail

repo=/home/ubuntu/SKN35-FINAL-6TEAM
github_api=https://api.github.com/repos/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM
deployed_revision=/var/www/buildwise/.buildwise-commit
export PATH="$HOME/.local/bin:$PATH"
cd "$repo"

commit=$(curl -fsS --max-time 15 "$github_api/git/ref/heads/main" |
    python3 -c 'import json, sys; print(json.load(sys.stdin)["object"]["sha"])')
[[ $commit =~ ^[0-9a-f]{40}$ ]]
if [[ -r $deployed_revision && $(<"$deployed_revision") == "$commit" && $(git rev-parse HEAD) == "$commit" ]]; then
    exit 0
fi

conclusion=$(curl -fsS --max-time 15 \
    "$github_api/actions/workflows/ci.yml/runs?branch=main&event=push&head_sha=$commit&per_page=1" |
    python3 -c '
import json, sys
runs = json.load(sys.stdin)["workflow_runs"]
if runs and runs[0]["head_sha"] == sys.argv[1] and runs[0]["status"] == "completed":
    print(runs[0]["conclusion"])
' "$commit")
if [[ $conclusion != success ]]; then
    echo "main의 CI 성공을 기다립니다 $commit"
    exit 0
fi

GIT_TERMINAL_PROMPT=0 git fetch --no-tags https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM.git refs/heads/main
if [[ $(git rev-parse FETCH_HEAD) != "$commit" ]]; then
    echo '더 최근 main 커밋이 있어 이 배포를 건너뜁니다.'
    exit 0
fi

stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
git archive "$commit" frontend contracts scripts/deploy-ec2.sh | tar -xf - -C "$stage"
(
    cd "$stage/frontend"
    export NVM_DIR="$HOME/.nvm"
    set +u
    . "$NVM_DIR/nvm.sh" --no-use
    nvm use --silent 24
    set -u
    npm ci --no-audit --no-fund
    npm run build
)
bash "$stage/scripts/deploy-ec2.sh" "$commit" "$stage/frontend/dist"
