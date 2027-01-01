#!/usr/bin/env bash
# Read-only evidence, no network, no model service, only the output tree writable.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
base="$(realpath -e "${CORPUS:-$PWD/run/stage}")"
out="$(realpath -m "${ANALYSIS:-$PWD/run/analysis}")"
# Keep writable extraction space inside the private run directory, away from evidence.
[[ "$out" == "$PWD/run/"* && "$out" != "$base" && "$out/" != "$base/"* && "$base/" != "$out/"* ]]
mkdir -p "$out"
[[ -O "$out" && ! -L "$out" ]]
test -s "$base/objects.jsonl"
script="${1:?provide a script name from src/}"
[[ "$script" =~ ^[a-z][a-z_0-9]*\.py$ && -f "$PWD/src/$script" ]]
shift
exec docker run --rm --network none --cap-drop ALL --security-opt=no-new-privileges \
  --read-only --tmpfs /tmp:rw,nosuid,noexec,size=512m --pids-limit 100 --memory 14g --cpus 8 \
  --user "$(id -u):$(id -g)" -v "$base:/data:ro" -v "$out:/out" \
  -v "$PWD/src:/src:ro" -v "$PWD/.venv/lib/python3.12/site-packages:/deps:ro" \
  -e PYTHONPATH=/deps:/src -e HOME=/tmp -e OPENBLAS_NUM_THREADS=1 -e OMP_NUM_THREADS=1 \
  python@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 \
  python -Bu "/src/$script" "$@"
