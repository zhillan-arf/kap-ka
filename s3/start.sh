#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
mkdir -p .runtime/{store,sock}
cd .runtime
if [[ ! -f weed.tgz ]]; then
    curl -fLsS --retry 2 https://github.com/seaweedfs/seaweedfs/releases/download/4.60/linux_amd64.tar.gz -o weed.tgz.tmp
    mv weed.tgz.tmp weed.tgz
fi
echo 'd1c8c636b15d227ef60415f4814586cd534b841b1685215a3ea4a6dc40573650  weed.tgz' | sha256sum -c
tar xzf weed.tgz weed
if [[ ! -f auth.json ]]; then
    python3 - <<'PY'
import json, secrets
with open('auth.json','x') as f:
    json.dump(dict(identities=[dict(name="trial",actions=["Admin"],credentials=[dict(accessKey=secrets.token_hex(10),secretKey=secrets.token_hex(24))])]), f)
PY
fi
docker run --name "kap-ka-s3-$(id -u)" --rm -d --network none --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" --memory 3g --cpus 3 -e HOME=/tmp \
  -v "$PWD/weed:/weed:ro" -v "$PWD/auth.json:/auth.json:ro" -v "$PWD/store:/store" -v "$PWD/sock:/socket" \
  alpine@sha256:48b0309ca019d89d40f670aa1bc06e426dc0931948452e8491e3d65087abc07d \
  /weed mini -ip=127.0.0.1 -ip.bind=127.0.0.1 -dir=/store -admin.ui=false -s3.config=/auth.json \
  -s3.localSocket=/socket/s3.sock -s3.port.iceberg=0 -s3.port.lance=0 -s3.iam=false \
  -master.volumeSizeLimitMB=1024 -volume.max=32 -bucket=kap-ka-trial
