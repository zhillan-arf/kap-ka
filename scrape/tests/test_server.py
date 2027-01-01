import csv
import io
from pathlib import Path
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError

from server_s3 import connect, probe


@pytest.mark.parametrize(
    "endpoint", ["", "http://remote.example", "https://user@example.org", "https://host/?key=value"]
)
def test_bad_endpoint(endpoint):
    with pytest.raises(ValueError, match="ENDPOINT"):
        connect({"KAPKA_S3_ENDPOINT": endpoint})


def test_probe():
    api = Mock()
    probe(api, "bucket")
    assert len(api.method_calls) == 1
    saved = {}

    def write(**kw):
        assert kw["IfNoneMatch"] == "*"
        if saved:
            raise ClientError(
                {"Error": {"Code": "PreconditionFailed"}, "ResponseMetadata": {"HTTPStatusCode": 412}},
                "PutObject",
            )
        saved.update(kw)

    api.put_object.side_effect = write
    api.get_object.side_effect = lambda **kw: {
        "Body": io.BytesIO(saved["Body"][1:17] if "Range" in kw else saved["Body"])
    }
    api.list_objects_v2.side_effect = lambda **kw: {"Contents": [{"Key": saved["Key"]}]}
    probe(api, "bucket", True)
    assert saved["Key"].startswith("kapka-probes/")
    api.delete_object.assert_not_called()
    with pytest.raises(RuntimeError, match="Conditional"):
        probe(Mock(), "bucket", True)


def test_server_inputs():
    base = Path(__file__).resolve().parents[2] / "handoff"
    with (base / "docs/JOURNAL_CATALOG.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 19507
    with (base / "docs/JOURNAL_CATALOG.txt").open() as f:
        assert [list(r.values()) for r in rows] == list(
            csv.reader(
                (line for line in f if not line.startswith("#")), delimiter="\t", quoting=csv.QUOTE_NONE
            )
        )
    with (base / "planning/NEXT_SAMPLE.csv").open() as f:
        sample = list(csv.DictReader(f))
    assert len(sample) == len({r["host"] for r in sample}) == 60
    for r in sample:
        assert rows[int(r["catalogue_row_including_header"]) - 2]["host"] == r["host"]
