"""Test restart recovery with a disposable Docker project and two synthetic PDFs."""

import json
import os
import secrets
import socket
import subprocess
import time
from io import BytesIO
from pathlib import Path

import httpx
from reportlab.pdfgen.canvas import Canvas


def synthetic_pdf(scale: int) -> bytes:
    buffer = BytesIO()
    pdf = Canvas(buffer, invariant=1)
    pdf.drawString(
        30, 740, "Synthetic restart test verifying independent reports and matching rows."
    )
    pdf.drawString(
        30, 710, "Result " + " ".join(str(scale * i / 10) for i in (10, 20, 23, 37, 48, 53, 85))
    )
    pdf.save()
    return buffer.getvalue()


def submit(client: httpx.Client, scale: int) -> str:
    response = client.post(
        "/v1/sessions",
        data={"metadata": json.dumps({"subject": "economics"})},
        files={"file": ("synthetic.pdf", synthetic_pdf(scale), "application/pdf")},
    )
    assert response.status_code == 202
    return response.headers["Location"]


def main():
    # Isolate both the volume and the network from the deployed stack.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    project = "kap-ka-qa-" + secrets.token_hex(8)
    key = secrets.token_urlsafe(32)
    env = {
        **os.environ,
        "EVAL_PORT": str(port),
        "EVAL_API_KEY": key,
        "EVAL_WEB_ENABLED": "false",
        "EVAL_LLM_URL": "",
        "EVAL_LLM_KEY": "",
        "EVAL_LLM_MODEL": "",
    }

    def compose(*args: str):
        subprocess.run(
            [
                "docker",
                "compose",
                "--env-file",
                os.devnull,
                "-f",
                "compose.yaml",
                "-p",
                project,
                *args,
            ],
            cwd=Path(__file__).resolve().parents[1],
            check=True,
            timeout=150,
            env=env,
        )

    def start():
        compose("up", "--no-build", "-d", "--wait", "--wait-timeout", "100")

    try:
        start()
        compose("stop", "worker")
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}",
            headers={"Authorization": "Bearer " + key},
            timeout=10,
            trust_env=False,
        ) as client:
            paths = [submit(client, scale) for scale in (1, 2)]
            assert all(client.get(p).json()["state"] == "queued" for p in paths)
            compose("restart", "--no-deps", "api")
            start()
            for _ in range(100):
                if all(client.get(p).json()["state"] == "completed" for p in paths):
                    break
                time.sleep(0.4)
            reports = [client.get(p + "/report").json() for p in paths]
            assert all(r["document"]["sha256"] for r in reports)
            print("Queued sessions completed after restart.", flush=True)
            compose("restart", "worker", "api")
            start()
            assert [client.get(p + "/report").json() for p in paths] == reports
            print("Reports unchanged after second restart.", flush=True)
            ids = [p.split("/")[-1] for p in paths]
            result = client.post("/v1/comparisons", json={"session_ids": ids}).json()
            assert result["matched_groups"] == 1 and result["candidate_pairs"]["numeric_row"] == 1
            assert result["matches"][0]["kind"] == "numeric_row"
            assert all(sid not in json.dumps(result) for sid in ids)
            assert all(client.delete(p).status_code == 204 for p in paths)
            print("Row comparison, ID privacy and deletion passed.", flush=True)
    finally:
        compose("down", "--volumes")


if __name__ == "__main__":
    main()
