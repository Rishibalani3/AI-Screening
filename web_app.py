#!/usr/bin/env python3
"""Candidate web interview (Phase 2, slices P2-S1 and P2-S2) on top of the screening_poc engine.

Purpose: serve the candidate page and its JSON API, accept invites and clean-up calls from Business Central,
and create hand-made local links for testing. Local and synthetic only: no hosting yet (later slices).

    python web_app.py link --role "Junior Python Developer" --resume test_resumes/sample_resume.md
    python web_app.py serve
    python web_app.py sweep
"""

import argparse
import base64
import binascii
from datetime import datetime, timezone
import hmac
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time
from urllib.parse import urlsplit
from uuid import uuid4

from flask import Flask, jsonify, request

import screening_poc as engine
from web_finish import finish_session, mark_finished, sweep, utc_now
from web_store import SessionStore, hash_token


WEB_VERSION = "v1.0-dev"
TOPICS, FOLLOW_UPS = 3, 1  # Approved Phase 2 interview defaults.
LINK_SECONDS = 7 * 24 * 3600
# Longest time one step may hold a session: up to 3 requests of 60 seconds, plus a margin. If the server stops
# mid-call, the session continues after this time.
LEASE_SECONDS = 240
MAX_BODY_BYTES = 256 * 1024
MAX_INVITE_BYTES = 3 * 1024 * 1024  # A 2 MB resume (the engine's limit) in base64, plus the other fields.
MIN_KEY_CHARS = 32
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}


class ApiError(Exception):
    """An error with a message that is safe to show to the candidate."""

    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def default_db_path():
    """Outside the repository, so it is never committed and a synced project folder cannot lock it."""
    configured = os.environ.get("WEB_DB_PATH", "").strip()
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    return Path(configured) if configured else base / "ai-screening" / "web_sessions.db"


def new_session(role, resume_name, resume, mode, application_no=None):
    """A session in the transcript format; the topic plan is made when the candidate clicks Start."""
    session = {
        "schema": engine.BC_SCHEMA if application_no else engine.SCHEMA, "version": WEB_VERSION,
        "created_at_utc": utc_now(),
        "mode": mode, "status": "not_started",
        "job": {"title": role},
        "candidate": {"resume_file": resume_name, "resume_text": resume},
        "plan": {"source": None, "topic_count": TOPICS, "follow_ups_per_topic": FOLLOW_UPS, "topics": []},
        "turns": [],
    }
    if application_no:
        session.update(session_id=str(uuid4()), bc_application_no=application_no, bc_sync={"status": "pending"})
    return session


def create_link(store, base_url, role, resume_name, resume, mode, application_no=None, overwrite=False,
                valid_seconds=LINK_SECONDS):
    """Create a session and return (link, expiry time). The token is only in the link, after #, so servers
    never log it. A new link cancels earlier ones for the same application. Without overwrite, a started or
    finished interview is not replaced and the result is None."""
    def may_replace(record):
        started = record.data["status"] in {"in_progress", "completed", "user_finished"}
        return overwrite or not (started or record.finish_due is not None)

    token, expires_at = secrets.token_urlsafe(32), time.time() + valid_seconds
    created = store.create(hash_token(token), new_session(role, resume_name, resume, mode, application_no),
                           expires_at, application_no, {"overwrite": overwrite}, may_replace)
    return (f"{base_url}/#{token}", expires_at) if created else None


def iso_time(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="seconds")


def candidate_status(record):
    """not_started, in_progress, completed, expired or closed (replaced by a newer link, or blocked)."""
    status = record.data["status"]
    if status in {"cancelled", "blocked"}:
        return "closed"
    if record.expired or status == "interrupted":
        return "expired"
    return "completed" if status == "user_finished" else status


def candidate_state(record):
    """What the candidate's page may see: never the resume, plan evidence, model, earlier answers or sync."""
    session = record.data
    state = {"status": candidate_status(record), "role": session["job"]["title"]}
    if state["status"] == "completed":
        state["finish_pending"] = record.finish_due is not None  # The page then asks for the review and sync.
    if state["status"] in {"not_started", "in_progress"}:
        state["expires_at"] = iso_time(record.expires_at)
    if state["status"] != "in_progress":
        return state
    turn = session["turns"][-1] if session["turns"] else None
    if turn and turn["answer"] is None:
        topics = session["plan"]["topics"]
        position = engine.topic_position(session, turn)
        state.update(step="question", question={
            "number": turn["number"], "text": turn["question"], "topic": topics[position - 1]["name"],
            "topic_number": position, "topic_count": len(topics)})
    else:
        state["step"] = "thinking" if record.leased else "ready"  # ready: the page asks for the next question.
    return state


def read_invite(body):
    """Check an invite from Business Central and return the create_link() values."""
    body = body if isinstance(body, dict) else {}
    texts = {name: body.get(name) for name in ("application_no", "role", "mode", "resume_base64")}
    for name, limit in (("application_no", 50), ("role", 200), ("mode", 20), ("resume_base64", MAX_INVITE_BYTES)):
        value = texts[name]
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ApiError(400, "bad_request", f"{name} is missing or not valid.")
        texts[name] = value.strip()
    if not texts["application_no"].isprintable() or not texts["role"].isprintable():
        raise ApiError(400, "bad_request", "application_no and role must be single-line text.")
    if texts["mode"] not in engine.MODE_FOCUS:
        raise ApiError(400, "bad_request", "mode must be technical, hr or mixed.")
    overwrite = body.get("overwrite", False)
    if not isinstance(overwrite, bool):
        raise ApiError(400, "bad_request", "overwrite must be true or false.")
    try:
        content = base64.b64decode(texts["resume_base64"], validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ApiError(400, "bad_request", "resume_base64 is not valid base64.") from exc
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "resume.pdf"
        path.write_bytes(content)
        try:
            resume = engine.read_resume(path)
        except engine.PocError as exc:
            raise ApiError(422, "unreadable_resume", str(exc)) from exc
    return dict(role=texts["role"], resume_name=path.name, resume=resume, mode=texts["mode"],
                application_no=texts["application_no"], overwrite=overwrite)


def create_app(store, settings, service_key="", public_url="http://127.0.0.1:8000"):
    app = Flask(__name__, static_folder="web_static", static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"] = MAX_INVITE_BYTES

    @app.before_request
    def limit_body():
        if request.path != "/api/invites" and (request.content_length or 0) > MAX_BODY_BYTES:
            raise ApiError(413, "too_large", "That answer is too long to send. Please shorten it.")

    def require_service():
        """Only Business Central holds this key. It never opens an interview, and link tokens never open this."""
        if not service_key:
            raise ApiError(503, "not_configured", "The service key is not set on the server.")
        expected = f"Bearer {service_key}".encode("utf-8")
        if not hmac.compare_digest(request.headers.get("Authorization", "").encode("utf-8"), expected):
            raise ApiError(401, "not_allowed", "The service key is missing or wrong.")

    def token():
        scheme, _, value = request.headers.get("Authorization", "").partition(" ")
        if scheme != "Bearer" or not value:
            raise ApiError(404, "unknown_link", "This interview link is not valid.")
        return hash_token(value)

    def found(record):
        if record is None:
            raise ApiError(404, "unknown_link", "This interview link is not valid.")
        return record

    def take_lease(record):
        """Claim the model call for this session, or return None when nothing is due or another request has it."""
        turns = record.data["turns"]
        if (candidate_status(record) != "in_progress" or record.leased
                or (turns and turns[-1]["answer"] is None)):
            return None
        record.lease_id, record.lease_until = secrets.token_hex(8), time.time() + LEASE_SECONDS
        return record.lease_id

    def save_step(link, lease_id, change=lambda record: None, release=False):
        """Save one step of the lease holder's work. False: the lease was lost, so the result is dropped."""
        with store.edit(link) as record:
            if found(record).lease_id != lease_id:
                return False
            change(record)
            if release:
                record.release()
            else:
                record.lease_until = time.time() + LEASE_SECONDS  # Each step gets the full time.
            return True

    def open_in_bc(link, lease_id, record):
        """Once per interview: the existing guard check and In Progress update. False: stop here.

        If Business Central cannot be reached, the interview continues and the final sync tries again."""
        session = record.data
        engine.bc_setup(session, record.application_no, record.meta.get("overwrite", False))
        blocked = session["status"] == "blocked"

        def opened(saved):
            saved.meta["bc_opened"] = True
            saved.data["bc_sync"] = session["bc_sync"]
            if blocked:
                saved.data.update(status="blocked", ended_at_utc=utc_now())
        return save_step(link, lease_id, opened, release=blocked) and not blocked

    def ask_next(link, lease_id):
        """Plan if needed, then get the next question. Every saved answer is already stored at this point."""
        if lease_id is None:
            return
        try:
            record = store.load(link)
            session = record.data
            if record.application_no and not record.meta.get("bc_opened"):
                if not open_in_bc(link, lease_id, record):
                    return
            if not session["plan"]["topics"]:
                engine.plan_topics(session, settings, session["plan"]["topic_count"])
                if not save_step(link, lease_id, lambda saved: saved.data.update(plan=session["plan"])):
                    return
            turn = engine.next_turn(session, settings)

            def finish(saved):
                if turn is None:
                    mark_finished(saved, "completed")
                else:
                    saved.data["turns"].append(turn)
            save_step(link, lease_id, finish, release=True)
        except Exception as exc:
            save_step(link, lease_id, release=True)  # The page can retry at once.
            if not isinstance(exc, engine.PocError):
                raise
            app.logger.error("Model step failed: %s", exc)  # PocError text is redacted; the candidate sees less.
            raise ApiError(502, "try_again", "The next question could not be prepared. Please try again.") from exc

    @app.get("/")
    def page():
        return app.send_static_file("index.html")

    @app.get("/api/state")
    def state():
        return jsonify(candidate_state(found(store.load(token()))))

    @app.post("/api/start")
    def start():
        link = token()
        with store.edit(link) as record:
            if candidate_status(found(record)) == "not_started":
                record.data.update(status="in_progress", model=settings["model"], wire_api=settings["wire"],
                                   started_at_utc=utc_now())
            lease_id = take_lease(record)
        ask_next(link, lease_id)
        return jsonify(candidate_state(found(store.load(link))))

    @app.post("/api/next")
    def next_question():
        """Continue after a refresh, a model error or a restart. Harmless when a question is already open."""
        link = token()
        with store.edit(link) as record:
            lease_id = take_lease(found(record))
        ask_next(link, lease_id)
        return jsonify(candidate_state(found(store.load(link))))

    @app.post("/api/answer")
    def answer():
        link = token()
        body = request.get_json(silent=True)
        body = body if isinstance(body, dict) else {}
        number, text = body.get("number"), body.get("answer")
        if type(number) is not int or not isinstance(text, str):
            raise ApiError(400, "bad_request", "The answer could not be read. Please reload the page.")
        text = text.strip()
        if not text:
            raise ApiError(400, "empty_answer", "Please enter an answer.")
        duplicate = truncated = False
        lease_id = None
        with store.edit(link) as record:
            turns = found(record).data["turns"]
            if not 1 <= number <= len(turns):
                raise ApiError(409, "wrong_question", "That question is not open. Please reload the page.")
            if turns[number - 1]["answer"] is not None:
                duplicate = True  # A double click, a resend or a second tab: the first answer stands.
            elif candidate_status(record) == "in_progress":  # Otherwise nothing is saved; the state says why.
                truncated = engine.record_answer(turns[number - 1], text)
                lease_id = take_lease(record)
        # The answer is committed before the model is called.
        ask_next(link, lease_id)
        result = candidate_state(found(store.load(link)))
        result.update(duplicate=duplicate, truncated=truncated)
        return jsonify(result)

    @app.post("/api/finish")
    def finish_early():
        """The candidate chose to stop. An open question stays unanswered, as with done in the terminal."""
        link = token()
        with store.edit(link) as record:
            if candidate_status(found(record)) == "in_progress":
                if not record.data["turns"]:
                    raise ApiError(409, "not_ready", "The interview is still being prepared. Please try again.")
                mark_finished(record, "user_finished")
        return jsonify(candidate_state(found(store.load(link))))

    @app.post("/api/complete")
    def complete():
        """Sent by the finished page: review and sync now. The candidate never sees the outcome; if this is
        cut off or fails, the clean-up run tries again."""
        link = token()
        found(store.load(link))
        finish_session(store, settings, link)
        return jsonify(ok=True)

    @app.post("/api/invites")
    def invite():
        require_service()
        values = read_invite(request.get_json(silent=True))
        created = create_link(store, public_url, **values)
        if created is None:
            raise ApiError(409, "interview_exists", "This application already has a started or finished interview. "
                                                    "Confirm that it should be replaced.")
        return jsonify(link=created[0], expires_at=iso_time(created[1])), 201

    @app.post("/api/sweep")
    def clean_up():
        require_service()
        return jsonify(sweep(store, settings))

    @app.errorhandler(ApiError)
    def api_error(exc):
        return jsonify(error=exc.code, message=exc.message), exc.status

    @app.errorhandler(413)
    def too_large(exc):
        return jsonify(error="too_large", message="The request is too large. The resume limit is 2 MB."), 413

    @app.errorhandler(500)
    def server_error(exc):
        return jsonify(error="server_error", message="Something went wrong. Please try again."), 500

    @app.after_request
    def headers(response):
        response.headers.update(SECURITY_HEADERS)
        return response

    return app


def service_settings(port):
    """Return (service key, public URL) from the environment; the key is needed only for Business Central calls."""
    key = os.environ.get("WEB_SERVICE_KEY", "").strip()
    if key and (len(key) < MIN_KEY_CHARS or not key.isascii() or not key.isprintable()):
        raise engine.PocError(f"WEB_SERVICE_KEY must be at least {MIN_KEY_CHARS} plain characters.")
    url = os.environ.get("WEB_PUBLIC_URL", "").strip().rstrip("/") or f"http://127.0.0.1:{port}"
    parts = urlsplit(url)
    local = parts.scheme == "http" and parts.hostname in {"127.0.0.1", "localhost"}
    if not parts.hostname or parts.query or parts.fragment or not (parts.scheme == "https" or local):
        raise engine.PocError("WEB_PUBLIC_URL must be the https address of this site, without a query or #.")
    return key, url


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    link = commands.add_parser("link", help="Create a local interview link from a synthetic resume")
    link.add_argument("--role", required=True)
    link.add_argument("--resume", required=True, help="Synthetic UTF-8 text/Markdown or PDF resume")
    link.add_argument("--mode", choices=sorted(engine.MODE_FOCUS), default="technical")
    link.add_argument("--bc-app-no", help="Sync the result to this Business Central application")
    link.add_argument("--bc-overwrite", action="store_true", help="Allow replacing a started or Completed screening")
    link.add_argument("--valid-minutes", type=int, default=LINK_SECONDS // 60, help="Default: 7 days")
    serve = commands.add_parser("serve", help="Run the local server (this computer only)")
    commands.add_parser("sweep", help="Close abandoned interviews and retry reviews and syncs, as the hourly job does")
    for command in (link, serve):
        command.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    try:
        store = SessionStore(default_db_path())
        if args.command == "link":
            path = Path(args.resume).expanduser().resolve()
            application_no = None if args.bc_app_no is None else args.bc_app_no.strip()
            if not args.role.strip() or application_no == "" or args.valid_minutes < 1:
                raise engine.PocError("Role title and application number must not be empty, and --valid-minutes "
                                      "must be at least 1.")
            created = create_link(store, f"http://127.0.0.1:{args.port}", args.role.strip(), path.name,
                                  engine.read_resume(path), args.mode, application_no, args.bc_overwrite,
                                  args.valid_minutes * 60)
            if created is None:
                raise engine.PocError("This application already has a started or finished interview. "
                                      "Add --bc-overwrite to replace it.")
            print(f"Interview link (shown once; only its hash is stored):\n{created[0]}\n"
                  f"Valid until {iso_time(created[1])}")
            return 0
        settings = engine.model_settings(os.environ.get("POC_MODEL", "").strip())
        if args.command == "sweep":
            print(", ".join(f"{name}: {count}" for name, count in sweep(store, settings).items()))
            return 0
        key, url = service_settings(args.port)
    except engine.PocError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    create_app(store, settings, key, url).run(host="127.0.0.1", port=args.port, threaded=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
