#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
docker_command=${DOCKER:-docker}
if ! command -v "$docker_command" >/dev/null && [[ -x /Applications/Docker.app/Contents/Resources/bin/docker ]]; then
    docker_command=/Applications/Docker.app/Contents/Resources/bin/docker
fi
"$docker_command" run --rm -i --network none --platform linux/amd64 --entrypoint python3 bolt-p1:cap8-1016383 -B -u - < regression.py
