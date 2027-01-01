# Trial S3 appliance

SeaweedFS mini 4.60 in Docker, Linux x86-64. The process runs as the calling UID, with no Docker network, no published ports, no added capabilities and a private host directory. The trial client signs S3 requests over a Unix socket. The Web UI and internal services are unreachable over the host network. The generated key is an administrator of this isolated service. Keep `.runtime/` private and out of backups and Git. Docker administrators can still access the files.

Run from the repository root after installing the [trial environment](../scrape/README.md).

```bash
s3/start.sh
# Wait for the S3 listener. Unsigned access should return 403.
curl -sS -o /dev/null -w '%{http_code}\n' --unix-socket s3/.runtime/sock/s3.sock http://localhost/kap-ka-trial/
scrape/.venv/bin/python scrape/src/store.py
s3/stop.sh
```

The round-trip command writes and removes the reserved key `test` in `kap-ka-trial`. Start reuses local state after a stop. Shutdown preserves the files until you have verified the independent export. The SeaweedFS volume files are implementation details. Restore the SHA-addressed raw files and manifest, never upload the volume files to a new bucket. The trial endpoint uses a pinned botocore transport override. Production needs a separate standard HTTPS client with scoped roles, bucket policies and restore tests. No remote configuration or credentials are included.

The start script verifies the SHA-256 for [SeaweedFS 4.60](https://github.com/seaweedfs/seaweedfs/releases/tag/4.60) and pins the Alpine image by digest. For another run use an empty, privately owned working directory on a machine with Docker, tar and curl. Keep at least 35 GB free for a full trial, plus room for dependencies and analysis. Check the service logs with `docker logs "kap-ka-s3-$(id -u)"` in a private terminal.
