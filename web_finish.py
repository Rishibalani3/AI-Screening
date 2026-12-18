"""Close out finished candidate interviews: review, Business Central sync, and the clean-up run (Phase 2, P2-S2).

Purpose: turn a finished or abandoned session into a summary and one sync through the existing
screening_poc.sync_to_bc(), so its rerun guard, ETag checks, upload order and status mapping stay in one place.
Every attempt is recorded, so a failed sync or a stopped server is picked up by the next clean-up run.
"""

from datetime import datetime, timezone
import logging
from pathlib import Path
import secrets
import tempfile
import time

import screening_poc as engine


LEASE_SECONDS = 600  # A review plus a full sync with every request near its 60-second timeout.
RETRY_SECONDS = 600  # Shortest wait between attempts for one session.
MAX_ATTEMPTS = 24  # About a day of hourly clean-up runs.
SWEEP_SECONDS = 60  # Start no new session after this, so the caller's request does not time out.
log = logging.getLogger("web_finish")


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def mark_finished(record, status):
    """End the interview now and make its review and sync due. Late model results are dropped."""
    record.data.update(status=status, ended_at_utc=utc_now())
    record.finish_due = time.time()
    record.release()


def write_summary(session, settings):
    """Return the summary text and set session["review"] when a model review was due."""
    if engine.answered_count(session) == 0:
        return engine.fallback_review(session)
    note = ""
    if session["status"] == "interrupted":
        note = (f"The candidate did not finish this interview before the link expired. "
                f"Questions answered: {engine.answered_count(session)}.")
    try:
        summary = engine.generate_review(session, settings, note)
        session["review"] = "generated"
        return summary
    except engine.PocError as exc:
        log.error("Review failed: %s", exc)  # PocError text is already redacted.
        session["review"] = "failed"
        return engine.fallback_review(session)


def sync(session, summary, application_no, overwrite, source):
    """Send one finished session to Business Central and return its bc_sync status."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "summary.md"
        path.write_bytes(summary.encode("utf-8"))
        status = engine.bc_remote_status(session, session.get("review") == "failed", path)
        engine.sync_to_bc(session, path, None, application_no, status, overwrite, source)
    return session["bc_sync"]["status"]


def finish_session(store, settings, key):
    """Try once to review and sync a finished session.

    Returns "done", "retry", "blocked", "gave_up", or None when nothing was due or another request has it."""
    with store.edit(key) as record:
        if (record is None or record.finish_due is None or record.finish_due > time.time() or record.leased):
            return None
        lease_id = record.lease_id = secrets.token_hex(8)
        record.lease_until = time.time() + LEASE_SECONDS
        record.meta["attempts"] = attempts = record.meta.get("attempts", 0) + 1
    session, meta = record.data, record.meta

    def save(outcome=None):
        with store.edit(key) as saved:
            if saved.lease_id != lease_id:
                return False  # A newer invite or another attempt took over.
            saved.meta["summary"] = meta.get("summary")
            for name in ("review", "bc_sync"):
                if name in session:
                    saved.data[name] = session[name]
            if outcome:
                saved.meta["outcome"] = outcome
                saved.finish_due = time.time() + RETRY_SECONDS if outcome == "retry" else None
                saved.release()
            return True

    outcome = "retry"
    try:
        if not meta.get("summary") or session.get("review") == "failed":
            meta["summary"] = write_summary(session, settings)
            if not save():  # A good review is kept, so a failed sync never pays for it twice.
                return None
        synced = "synced"
        if record.application_no:
            synced = sync(session, meta["summary"], record.application_no, meta.get("overwrite", False),
                          "interview" if attempts == 1 else "resync")
        if synced == "blocked":
            outcome = "blocked"
        elif synced == "synced" and session.get("review") != "failed":
            outcome = "done"
    except Exception as exc:
        log.error("Finishing a session failed (%s).", type(exc).__name__)  # No details: they may hold answers.
    if outcome == "retry" and attempts >= MAX_ATTEMPTS:
        outcome = "gave_up"
        log.error("A finished session was given up after %s attempts.", attempts)
    return outcome if save(outcome) else None


def sweep(store, settings):
    """Close abandoned interviews, then review and sync what is due. Safe to run at any time or twice at once."""
    stop = time.monotonic() + SWEEP_SECONDS
    result = {"closed": 0, "done": 0, "retry": 0, "blocked": 0, "gave_up": 0}
    for key in store.abandoned():
        with store.edit(key) as record:
            if record.expired and record.data["status"] == "in_progress":
                mark_finished(record, "interrupted")
                result["closed"] += 1
    for key in store.due():
        if time.monotonic() >= stop:
            break
        outcome = finish_session(store, settings, key)
        if outcome:
            result[outcome] += 1
    result["still_due"] = len(store.due())
    return result
