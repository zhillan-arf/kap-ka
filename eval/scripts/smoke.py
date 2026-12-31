"""Exercise a running Compose deployment with synthetic data and remove the test session."""

import argparse
import json
import os
import time
from io import BytesIO
from pathlib import Path

import httpx
import numpy as np
from dotenv import dotenv_values
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas


def sample(online: bool) -> bytes:
    out = BytesIO()
    canvas = Canvas(out, invariant=1)
    canvas.drawString(
        42, 730, "Synthetic editorial exercise. The sample contained 8 of 80 (12%) events."
    )
    canvas.drawString(42, 700, "For a conventional comparison, t(38) = 2.10, p = .004.")
    canvas.drawString(42, 670, "For a second group, OR = 1.43, 95% CI [1.11, 1.72], p = .63.")
    canvas.drawString(42, 640, "Integer scores n=4, M=2.00, SD=0.50.")
    texture = Image.fromarray(np.random.default_rng(269).integers(0, 256, (242, 242), np.uint8))
    composite = Image.new("L", (640, 360), "white")
    composite.paste(texture, (35, 53))
    composite.paste(texture.transpose(Image.Transpose.ROTATE_180), (350, 52))
    canvas.drawImage(ImageReader(composite), 42, 300, width=400, height=225)
    if online:
        canvas.drawString(
            42, 600, "Test identifiers only. DOI 10.1038/s41586-020-2649-2 and NCT04283461."
        )
        canvas.drawString(42, 570, "A critical reference only. DOI 10.1016/S0140-6736(20)31180-6.")
    canvas.save()
    return out.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--online", action="store_true", help="Also resolve two public test identifiers"
    )
    args = parser.parse_args()
    config = {**dotenv_values(Path(__file__).resolve().parents[1] / ".env"), **os.environ}
    port = int(config.get("EVAL_PORT", "8010"))
    headers = {}
    if key := config.get("EVAL_API_KEY"):
        headers["Authorization"] = f"Bearer {key}"
    metadata = {
        "subject": "medicine",
        "title": "Synthetic editorial exercise",
        "publication_status": "published" if args.online else "submitted",
        "allow_online": args.online,
    }
    with httpx.Client(
        base_url=f"http://127.0.0.1:{port}", headers=headers, trust_env=False, timeout=10
    ) as c:
        c.get("/health/ready").raise_for_status()
        assert len(c.get("/v1/subjects").raise_for_status().json()) == 7
        response = c.post(
            "/v1/sessions",
            data={"metadata": json.dumps(metadata)},
            files={"file": ("example.pdf", sample(args.online), "application/pdf")},
        )
        response.raise_for_status()
        assert response.status_code == 202
        path = response.headers["Location"]
        assert path == f"/v1/sessions/{response.json()['session_id']}"
        try:
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                status = c.get(path).json()
                if status.get("state") in ("failed", "completed"):
                    break
                time.sleep(0.4)
            assert status["state"] == "completed", status.get("error") or "Session did not finish"
            result = c.get(path + "/report").json()
            assert result["verdict"] == "review_required"
            expected = {
                "statistics",
                "proportions",
                "confidence_intervals",
                "integer_sd",
                "regions",
            }
            found = {f["check_id"] for f in result["findings"]}
            assert expected <= found, expected - found
            assert set(result["stage_ms"]) == {"extracting", "checking", "references", "reviewing"}
            assert result["conduct"] == "not_assessed"
            assert "Test register" in c.get(path + "/report.md").text
            if args.online:
                assert len(result["public_records"]) == 3 and "references" in found
                assert {(r["source"], r["status"]) for r in result["public_records"]} == {
                    ("ClinicalTrials.gov", "ok"),
                    ("Crossref", "ok"),
                }
                notices = [f for f in result["findings"] if f["check_id"] == "references"]
                assert any(
                    f["details"]["identifier"] == "10.1016/s0140-6736(20)31180-6"
                    and "retraction" in f["observation"]
                    for f in notices
                )
            else:
                assert not result["public_records"]
            print(
                f"{result['verdict']}, {len(result['findings'])} findings, {len(result['public_records'])} public records"
            )
        finally:
            assert c.delete(path).status_code == 204
            assert c.get(path).status_code == 404
    print("Both report formats and deletion verified.")


if __name__ == "__main__":
    main()
