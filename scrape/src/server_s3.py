"""Preflight a provisioned S3 endpoint. Default mode only checks bucket access."""

import argparse
import os
import re
import uuid
from contextlib import closing
from urllib.parse import urlsplit

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError


def connect(env):
    endpoint = env.get("KAPKA_S3_ENDPOINT", "")
    bucket = env.get("KAPKA_S3_BUCKET", "")
    region = env.get("KAPKA_S3_REGION", "")
    style = env.get("KAPKA_S3_STYLE", "path")
    u = urlsplit(endpoint)
    if (
        not u.hostname
        or u.username is not None
        or u.query
        or u.fragment
        or u.path not in ("", "/")
        or not (
            u.scheme == "https"
            or (u.scheme == "http" and u.hostname in ("127.0.0.1", "::1", "localhost"))
        )
    ):
        raise ValueError("Set KAPKA_S3_ENDPOINT to an HTTPS origin or loopback HTTP origin")
    if (
        not region
        or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket)
        or style not in ("path", "virtual")
    ):
        raise ValueError("Check KAPKA_S3_BUCKET, KAPKA_S3_REGION and KAPKA_S3_STYLE")
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=region,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": style},
            connect_timeout=5,
            read_timeout=30,
            retries={"mode": "standard", "total_max_attempts": 3},
            request_checksum_calculation="when_required",
        ),
    ), bucket


def probe(api, bucket, write=False):
    api.head_bucket(Bucket=bucket)
    if not write:
        return
    key = f"kapka-probes/{uuid.uuid4().hex}"
    print("Synthetic object retained for lifecycle expiry", key, flush=True)
    target = dict(Bucket=bucket, Key=key)
    body = os.urandom(4096)
    api.put_object(**target, Body=body, IfNoneMatch="*")
    try:
        api.put_object(**target, Body=b"conditional test", IfNoneMatch="*")
    except ClientError as exc:
        if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
            raise
    else:
        raise RuntimeError("Conditional creation did not prevent replacement")
    for args, expected in [({}, body), ({"Range": "bytes=1-16"}, body[1:17])]:
        with closing(api.get_object(**target, **args)["Body"]) as stream:
            if stream.read(len(expected) + 1) != expected:
                raise RuntimeError("Readback mismatch")
    if key not in {r["Key"] for r in api.list_objects_v2(Bucket=bucket, Prefix=key).get("Contents", [])}:
        raise RuntimeError("Probe missing from LIST")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write-test", action="store_true", help="Leave one synthetic object in kapka-probes/"
    )
    opts = parser.parse_args()
    probe(*connect(os.environ), write=opts.write_test)
    print("S3 synthetic checks passed" if opts.write_test else "Signed HeadBucket passed")
