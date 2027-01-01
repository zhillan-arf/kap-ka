#!/usr/bin/env bash
# Run only the installed PDF parser and deterministic rules from a local eval image.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
base="$(realpath -e "${CORPUS:?set CORPUS to a verified archive}")"
out="$(realpath -m "${ANALYSIS:-$PWD/run/analysis}")/baseline"
[[ "$out" == "$PWD/run/"* && ! -e "$out" && "$out/" != "$base/"* ]]
mkdir -p "$out"
extra=()
if [[ -r "${out%/*}/desk.json" ]]; then
    extra=(-v "${out%/*}/desk.json:/desk.json:ro")
fi
image="$(docker image inspect --format '{{.Id}}' "${EVAL_IMAGE:?supply local eval image ID}")"
echo "$image" > "$out/image.txt"
docker run --rm --pull never --network none --read-only --tmpfs /tmp:rw,nosuid,noexec,size=256m \
  --cap-drop ALL --security-opt no-new-privileges --pids-limit 160 --memory 10g --cpus 8 \
  --user "$(id -u):$(id -g)" -v "$base:/data:ro" -v "$out:/out" "${extra[@]}" \
  -v "$PWD/src/eval_bridge.py:/benchmark.py:ro" -e HOME=/tmp -e OMP_NUM_THREADS=1 \
  "$image" python -IBu /benchmark.py "$@" | tee "$out/run.log"
