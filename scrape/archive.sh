#!/usr/bin/env bash
# Copy without overwriting a prior archive. Re-hash the bytes on the receiving filesystem.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
parent=/data/zhillan
end="$parent/kap-ka-trial-20261231"
[[ -d "$parent" && -O "$parent" && ! -L "$parent" && ! -e "$end" && ! -L "$end" ]]
root="$(sha256sum run/stage/SHA256SUMS | cut -d' ' -f1)"
[[ "$root" == "${1:?supply trusted SHA256SUMS hash printed by export.py final}" ]]
partial="$(mktemp -d "$parent/.kap-ka-XXXXXXXXXX")"
setfacl -b -k "$partial"
chmod 700 "$partial"
printf 'Private staging at %s\n' "$partial"
.venv/bin/python src/transfer.py "$partial" "$root"
chmod 700 "$partial"
sync -f "$partial"
.venv/bin/python -I -c 'import sys; sys.path.insert(0,"src"); from export import verify; from pathlib import Path; verify(Path(sys.argv[1]),sys.argv[2])' "$partial" "$root"
mv -nT "$partial" "$end"
[[ ! -e "$partial" && -O "$end" && ! -L "$end" ]]
printf 'Verified and placed at %s\n' "$end"
