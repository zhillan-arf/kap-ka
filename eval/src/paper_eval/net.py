"""Bounded HTTP response reader for identifier lookups and the local model."""

import time

import httpx


def request_bytes(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    limit: int,
    timeout: float,
    headers: dict[str, str] | None = None,
    payload: dict | None = None,
) -> bytes:
    deadline = time.monotonic() + timeout
    with client.stream(
        method,
        url,
        headers={"Accept": "application/json", "Accept-Encoding": "identity", **(headers or {})},
        json=payload,
        timeout=timeout,
        follow_redirects=False,
    ) as response:
        response.raise_for_status()
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise ValueError("Unsupported content encoding")
        data = bytearray()
        for chunk in response.iter_bytes():
            if len(data) + len(chunk) > limit or time.monotonic() > deadline:
                raise ValueError("Response limit exceeded")
            data.extend(chunk)
        return bytes(data)
