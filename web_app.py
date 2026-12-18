#!/usr/bin/env python3
"""Candidate web interview (Phase 2, slice P2-S1): local browser Q&A on top of the screening_poc engine.

Purpose: serve the candidate page and a small JSON API, and create hand-made local links for testing.
Local and synthetic only: no Business Central calls, review, link expiry or hosting yet (later slices).

    python web_app.py link --role "Junior Python Developer" --resume test_resumes/sample_resume.md
    python web_app.py serve
"""

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import secrets
import sys
import time

from flask import Flask, jsonify, request

import screening_poc as engine
from web_store import SessionStore


WEB_VERSION = "v1.0-dev"
TOPICS, FOLLOW_UPS = 3, 1  # Approved Phase 2 interview defaults.
# Longest time one request may hold a session: up to 3 model steps of 60 seconds, plus a margin. If the server
# stops mid-call, the session continues after this time.
LEASE_SECONDS = 240
MAX_BODY_BYTES = 256 * 1024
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


def new_session(role, resume_name, resume, mode):
    """A session in the transcript format; the topic plan is made when the candidate clicks Start."""
    return {
        "schema": engine.SCHEMA, "version": WEB_VERSION,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "mode": mode, "status": "not_started",
        "job": {"title": role},
        "candidate": {"resume_file": resume_name, "resume_text": resume},
        "plan": {"source": None, "topic_count": TOPICS, "follow_ups_per_topic": FOLLOW_UPS, "topics": []},
        "turns": [],
    }


def create_link(store, base_url, role, resume_name, resume, mode):
    """Create a session and return its link. The token is only in the link, after #, so servers never log it."""
    token = secrets.token_urlsafe(32)
    store.create(token, new_session(role, resume_name, resume, mode))
    return f"{base_url}/#{token}"


def candidate_state(record):
    """What the candidate's page may see: never the resume, plan evidence, model or earlier answers."""
    session = record.data
    state = {"status": session["status"], "role": session["job"]["title"]}
    if session["status"] != "in_progress":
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


def create_app(store, settings):
    app = Flask(__name__, static_folder="web_static", static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"] = MAX_BODY_BYTES

    def token():
        scheme, _, value = request.headers.get("Authorization", "").partition(" ")
        if scheme != "Bearer" or not value:
            raise ApiError(404, "unknown_link", "This interview link is not valid.")
        return value

    def found(record):
        if record is None:
            raise ApiError(404, "unknown_link", "This interview link is not valid.")
        return record

    def take_lease(record):
        """Claim the model call for this session, or return None when nothing is due or another request has it."""
        turns = record.data["turns"]
        if (record.data["status"] != "in_progress" or record.leased
                or (turns and turns[-1]["answer"] is None)):
            return None
        record.lease_id, record.lease_until = secrets.token_hex(8), time.time() + LEASE_SECONDS
        return record.lease_id

    def save_step(link, lease_id, change=lambda session: None, release=False):
        """Save one step of the lease holder's work. False: the lease was lost, so the result is dropped."""
        with store.edit(link) as record:
            if found(record).lease_id != lease_id:
                return False
            change(record.data)
            if release:
                record.lease_id, record.lease_until = None, 0
            return True

    def ask_next(link, lease_id):
        """Plan if needed, then get the next question. Every saved answer is already stored at this point."""
        if lease_id is None:
            return
        try:
            session = store.load(link).data
            if not session["plan"]["topics"]:
                engine.plan_topics(session, settings, session["plan"]["topic_count"])
                if not save_step(link, lease_id, lambda saved: saved.update(plan=session["plan"])):
                    return
            turn = engine.next_turn(session, settings)

            def finish(saved):
                if turn is None:
                    saved.update(status="completed", ended_at_utc=datetime.now(timezone.utc).isoformat())
                else:
                    saved["turns"].append(turn)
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
            if found(record).data["status"] == "not_started":
                record.data.update(status="in_progress", model=settings["model"], wire_api=settings["wire"],
                                   started_at_utc=datetime.now(timezone.utc).isoformat())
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
            else:
                truncated = engine.record_answer(turns[number - 1], text)
                lease_id = take_lease(record)
        # The answer is committed before the model is called.
        ask_next(link, lease_id)
        result = candidate_state(found(store.load(link)))
        result.update(duplicate=duplicate, truncated=truncated)
        return jsonify(result)

    @app.errorhandler(ApiError)
    def api_error(exc):
        return jsonify(error=exc.code, message=exc.message), exc.status

    @app.errorhandler(413)
    def too_large(exc):
        return jsonify(error="too_large", message="That answer is too long to send. Please shorten it."), 413

    @app.errorhandler(500)
    def server_error(exc):
        return jsonify(error="server_error", message="Something went wrong. Please try again."), 500

    @app.after_request
    def headers(response):
        response.headers.update(SECURITY_HEADERS)
        return response

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    link = commands.add_parser("link", help="Create a local interview link from a synthetic resume")
    link.add_argument("--role", required=True)
    link.add_argument("--resume", required=True, help="Synthetic UTF-8 text/Markdown or PDF resume")
    link.add_argument("--mode", choices=sorted(engine.MODE_FOCUS), default="technical")
    serve = commands.add_parser("serve", help="Run the local server (this computer only)")
    for command in (link, serve):
        command.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    try:
        store = SessionStore(default_db_path())
        if args.command == "link":
            path = Path(args.resume).expanduser().resolve()
            if not args.role.strip():
                raise engine.PocError("Role title must not be empty.")
            url = create_link(store, f"http://127.0.0.1:{args.port}", args.role.strip(), path.name,
                              engine.read_resume(path), args.mode)
            print(f"Interview link (shown once; only its hash is stored):\n{url}")
            return 0
        settings = engine.model_settings(os.environ.get("POC_MODEL", "").strip())
    except engine.PocError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    create_app(store, settings).run(host="127.0.0.1", port=args.port, threaded=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
