"""Long-lived single-job worker with fenced, renewable leases."""

import logging
import os
import secrets
import signal
import sqlite3
import threading
from contextlib import contextmanager

import httpx

from .config import Settings
from .extraction import ExtractionFailed
from .models import Subject
from .pipeline import evaluate
from .playbooks import load_skill
from .store import Job, LeaseLost, Store

log = logging.getLogger(__name__)


@contextmanager
def _heartbeat(store: Store, worker: str, job: Job):
    done = threading.Event()

    def renew():
        while not done.wait(store.settings.lease_seconds / 3):
            try:
                store.renew(job)
                store.heartbeat(worker)
            except LeaseLost:
                return
            except sqlite3.Error:
                log.warning("Database unavailable during heartbeat")

    thread = threading.Thread(target=renew, daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join()


def run_once(store: Store, worker: str) -> bool:
    store.heartbeat(worker)
    job = store.claim()
    if job is None:
        return False
    try:
        try:
            # Separate clients ensure that secrets and cookies are never shared between
            # public sources, the private model, or successive sessions.
            with (
                _heartbeat(store, worker, job),
                httpx.Client(trust_env=False) as web,
                httpx.Client(trust_env=False) as model,
            ):
                report = evaluate(
                    job, store.settings, lambda stage: store.renew(job, stage), web=web, model=model
                )
        except ExtractionFailed as exc:
            store.finish(job, error=exc.code)
        except (LeaseLost, sqlite3.Error):
            raise
        except Exception as exc:
            # Request data, exception messages and session identifiers are sensitive.
            log.error("Screening failed (%s)", type(exc).__name__)
            store.finish(job, error="processing_error")
        else:
            store.finish(job, report=report)
    except LeaseLost:
        log.info("Job released before publication")
    return True


def main():
    os.umask(0o077)
    logging.basicConfig(level=logging.WARNING)
    settings = Settings()
    store = Store(settings)
    store.initialize()
    for subject in Subject:
        load_skill(subject)
    stopping = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopping.set())
    worker = secrets.token_hex(12)
    while not stopping.is_set():
        try:
            busy = run_once(store, worker)
        except sqlite3.Error:
            log.error("Job database unavailable")
            busy = False
        if not busy:
            stopping.wait(settings.poll_seconds)


if __name__ == "__main__":
    main()
