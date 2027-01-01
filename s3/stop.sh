#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
name="kap-ka-s3-$(id -u)"
# Guard against stopping an unrelated container with the same name.
mounts="$(docker inspect --format '{{range .Mounts}}{{println .Source}}{{end}}' "$name")"
grep -Fxq "$PWD/.runtime/store" <<<"$mounts"
docker stop --time 45 "$name"
