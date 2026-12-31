import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import make_pdf

from paper_eval.models import Metadata, State
from paper_eval.store import LeaseLost, QueueFull, Store, digest
from paper_eval.worker import run_once

PAPER = Metadata(subject="physics")


def expire_lease(store, job):
    with store.connect(write=True) as db:
        db.execute("UPDATE sessions SET lease_until=0 WHERE token_digest=?", (job.key,))


def test_exclusive_claim_and_restart(store):
    session = store.enqueue(PAPER, b"any")
    restarted = Store(store.settings)
    restarted.initialize()
    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs = list(pool.map(lambda _: restarted.claim(), range(12)))
    assert sum(j is not None for j in jobs) == 1
    job = next(j for j in jobs if j)
    assert job.key == digest(session.session_id.encode())
    assert job.pdf == b"any"
    assert store.get(session.session_id).attempts == 1
    expire_lease(store, job)
    replacement = restarted.claim()
    assert replacement.owner != job.owner and replacement.key == job.key
    with pytest.raises(LeaseLost):
        store.renew(job)
    with pytest.raises(LeaseLost):
        store.finish(job, error="processing_error")
    restarted.renew(replacement, "reviewing")
    current = store.get(session.session_id)
    assert current.stage == "reviewing" and current.attempts == 2
    restarted.finish(replacement, error="invalid_pdf")
    assert store.get(session.session_id).error == "invalid_pdf"
    assert store.claim() is None


def test_interruption_limit(store):
    session = store.enqueue(PAPER, b"any")
    for _ in range(store.settings.max_attempts):
        expire_lease(store, store.claim())
    assert store.claim() is None
    final = store.get(session.session_id)
    assert final.state == State.FAILED and final.error == "worker_interrupted"


@pytest.mark.parametrize("action", ["expire", "delete"])
def test_no_resurrection_after_delete_or_expiry(store, action):
    session = store.enqueue(PAPER, b"any")
    job = store.claim()
    if action == "expire":
        with store.connect(write=True) as db:
            db.execute("UPDATE sessions SET expires_at=?", (time.time() - 1,))
    else:
        assert store.delete(session.session_id)
    assert store.get(session.session_id) is None
    assert store.report(session.session_id) is None
    with pytest.raises(LeaseLost):
        store.finish(job, error="processing_error")
    assert store.claim() is None
    with store.connect() as db:
        assert db.execute("SELECT count(*) FROM originals").fetchone()[0] == 0


def test_capacity_and_logical_release(settings):
    store = Store(settings.model_copy(update={"max_pending": 1, "max_stored_mb": 1}))
    store.initialize()
    s = store.enqueue(PAPER, b"x" * 1_048_576)
    with pytest.raises(QueueFull):
        store.enqueue(PAPER, b"y")
    store.finish(store.claim(), error="processing_error")
    with pytest.raises(QueueFull):
        store.enqueue(PAPER, b"y")
    assert store.delete(s.session_id)
    store.enqueue(PAPER, b"again")


def test_checksum_before_processing(store):
    s = store.enqueue(PAPER, b"abc")
    with store.connect(write=True) as db:
        db.execute("UPDATE originals SET pdf=?", (b"mismatch",))
    assert run_once(store, "test")
    assert store.get(s.session_id).error == "integrity_error"


def test_expiry_and_worker_liveness(store):
    assert not store.ready()
    assert not run_once(store, "test")
    assert store.ready()
    with store.connect(write=True) as db:
        db.execute("UPDATE workers SET heartbeat=0")
    assert not store.ready()


def test_generic_failure_is_redacted(store, monkeypatch, caplog):
    def fail(*args, **kwargs):
        raise RuntimeError("DO NOT LEAK THIS STRING")

    s = store.enqueue(PAPER, make_pdf("test"))
    monkeypatch.setattr("paper_eval.worker.evaluate", fail)
    assert run_once(store, "test")
    assert store.get(s.session_id).error == "processing_error"
    assert "DO NOT LEAK" not in caplog.text and s.session_id not in caplog.text
