"""Only the local trial socket is reachable through this client."""

import json
import socket
from pathlib import Path

import boto3
from botocore.awsrequest import AWSHTTPConnection, AWSHTTPConnectionPool
from botocore.config import Config

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / "s3/.runtime"
RUN = ROOT / "scrape/run"
BUCKET = "kap-ka-trial"


class UnixConnection(AWSHTTPConnection):
    def _new_conn(self):
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(self.timeout)
        s.connect(str(RUNTIME / "sock/s3.sock"))
        return s


class UnixPool(AWSHTTPConnectionPool):
    ConnectionCls = UnixConnection


def client():
    credentials = json.loads((RUNTIME / "auth.json").read_text())["identities"][0]["credentials"][0]
    api = boto3.client(
        "s3",
        endpoint_url="http://localhost:8333",
        region_name="us-east-1",
        aws_access_key_id=credentials["accessKey"],
        aws_secret_access_key=credentials["secretKey"],
        config=Config(
            proxies={},
            s3={"addressing_style": "path"},
            max_pool_connections=24,
            retries={"max_attempts": 3, "mode": "standard"},
            request_checksum_calculation="when_required",
        ),
    )
    manager = api._endpoint.http_session._manager
    manager.pool_classes_by_scheme = {"http": UnixPool}
    return api


def key(digest):
    return f"raw/sha256/{digest[:2]}/{digest}"


if __name__ == "__main__":
    c = client()
    c.head_bucket(Bucket=BUCKET)
    c.put_object(Bucket=BUCKET, Key="test", Body=b"trial")
    assert c.get_object(Bucket=BUCKET, Key="test")["Body"].read() == b"trial"
    c.delete_object(Bucket=BUCKET, Key="test")
    print("S3 round trip OK")
