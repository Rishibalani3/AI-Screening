"""Local behaviour checks for the candidate web interview (no external network, synthetic data).

Purpose: cover the P2-S1 rules with the fake model (start, refresh, resume, double submit, the 4,000-character
cap, [[NEXT_TOPIC]], save-before-model, what the page may see) and the P2-S2 rules with the fake model and fake
Business Central (invites, reissue, expiry, every ending, the rerun guard, retries and recovery).

Run from the repository folder:  python -m unittest -v test_web_app
"""

import base64
from contextlib import redirect_stderr
from http.server import HTTPServer
import io
import json
import logging
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import bc_client
import screening_poc as engine
import test_screening_poc as terminal_tests
from test_screening_poc import PDF_RESUME, RESUME, REVIEW_TEXT, FakeBusinessCentral, FakeModel, pypdf
import web_app
import web_finish
from web_store import SessionStore, hash_token


SERVICE_KEY = "synthetic-service-key-0123456789abcdef"


class WebCase(unittest.TestCase):
    """Shared setup: the fake model, a temporary database and an environment without the owner's settings."""

    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeModel)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        logging.disable(logging.CRITICAL)  # Expected model errors would otherwise clutter the output.

    @classmethod
    def tearDownClass(cls):
        logging.disable(logging.NOTSET)
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeModel.calls.clear()
        FakeModel.mode = "normal"
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        clean = {name: value for name, value in os.environ.items() if not name.startswith(("POC_", "BC_", "WEB_"))}
        environment = patch.dict(os.environ, clean, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        self.notices = io.StringIO()  # The engine prints Business Central notices to stderr.
        quiet = redirect_stderr(self.notices)
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.settings = {"endpoint": f"http://127.0.0.1:{self.server.server_port}/v1/responses",
                         "wire": "responses", "key": "test-key-123", "header": "Authorization",
                         "model": "test-model"}
        self.resume = RESUME.read_text(encoding="utf-8").strip()
        self.open_app()
        self.token = self.new_link()

    def open_app(self):
        """Start the app on the same database file; calling it again simulates a server restart."""
        self.store = SessionStore(self.tmp / "sessions.db")
        self.app = web_app.create_app(self.store, self.settings, SERVICE_KEY)

    def new_link(self, mode="technical", **options):
        url, _ = web_app.create_link(self.store, "http://127.0.0.1:8000", "Junior Analyst", RESUME.name,
                                     self.resume, mode, **options)
        return url.split("#")[1]

    @staticmethod
    def later(seconds):
        """Move the clock forward for expiry, leases and retries."""
        now = time.time
        return patch("time.time", lambda: now() + seconds)

    def api(self, method, path, body=None, token=None):
        response = self.app.test_client().open(
            path, method=method, json=body, headers={"Authorization": f"Bearer {token or self.token}"})
        return response.status_code, response.get_json()

    def state(self):
        return self.api("GET", "/api/state")[1]

    def start(self):
        status, state = self.api("POST", "/api/start")
        self.assertEqual((status, state["step"]), (200, "question"), state)
        return state

    def answer(self, number, text="My synthetic answer."):
        return self.api("POST", "/api/answer", {"number": number, "answer": text})

    def saved(self):
        return self.record().data

    def record(self):
        return self.store.load(hash_token(self.token))

    def review_calls(self):
        return sum(call["body"]["input"][0]["content"].startswith("Write a scannable review")
                   for call in FakeModel.calls)

    def finish(self):
        state = self.start()
        while state["status"] == "in_progress":
            _, state = self.answer(state["question"]["number"])
        return state


class WebAppTests(WebCase):
    # Link and page

    def test_only_the_token_hash_is_stored(self):
        raw = (self.tmp / "sessions.db").read_bytes()
        self.assertNotIn(self.token.encode(), raw)
        self.assertIn(hash_token(self.token).encode(), raw)

    def test_opening_the_link_changes_nothing(self):
        before = (self.tmp / "sessions.db").read_bytes()
        page = self.app.test_client().get("/")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(self.state(), {"status": "not_started", "role": "Junior Analyst",
                                        "expires_at": web_app.iso_time(self.record().expires_at)})
        self.assertEqual(self.api("POST", "/api/next")[1]["status"], "not_started")
        self.assertEqual(self.saved()["status"], "not_started")
        self.assertEqual(FakeModel.calls, [])
        self.assertEqual(len(before), len((self.tmp / "sessions.db").read_bytes()))
        page.close()

    def test_unknown_or_missing_token_is_refused_everywhere(self):
        for method, path in (("GET", "/api/state"), ("POST", "/api/start"), ("POST", "/api/next"),
                             ("POST", "/api/answer"), ("POST", "/api/finish"), ("POST", "/api/complete")):
            body = {"number": 1, "answer": "x"} if path == "/api/answer" else None
            for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": self.token}):
                with self.subTest(path=path, headers=list(headers)):
                    response = self.app.test_client().open(path, method=method, json=body, headers=headers)
                    self.assertEqual((response.status_code, response.get_json()["error"]), (404, "unknown_link"))
        self.assertEqual(FakeModel.calls, [])

    def test_security_headers_on_page_files_and_api(self):
        for path in ("/", "/static/app.js", "/static/style.css", "/api/state"):
            with self.subTest(path=path):
                response = self.app.test_client().get(path)
                self.assertIn("script-src 'self'", response.headers["Content-Security-Policy"])
                self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                response.close()

    def test_candidate_never_sees_resume_evidence_or_model(self):
        seen = json.dumps(self.start()) + json.dumps(self.answer(1)[1]) + json.dumps(self.state())
        for hidden in ("duplicate records", "why_relevant", "test-model", "resume", self.resume[:40]):
            self.assertNotIn(hidden, seen)

    # Interview flow

    def test_full_interview_matches_the_terminal_interview(self):
        """Same model requests (review included), turns and summary as the terminal script."""
        for mode in ("normal", "next_topic", "marker_text", "opening_marker_retry", "always_marker", "bad_plan"):
            with self.subTest(mode=mode):
                FakeModel.mode = mode
                self.token = self.new_link()
                FakeModel.calls.clear()
                self.assertEqual(self.finish(), {"status": "completed", "role": "Junior Analyst",
                                                 "finish_pending": True, "duplicate": False, "truncated": False})
                self.assertEqual(self.api("POST", "/api/complete"), (200, {"ok": True}))
                web_calls = [call["body"] for call in FakeModel.calls]
                FakeModel.calls.clear()
                root = self.tmp / f"cli-{mode}"
                with (patch.object(engine, "ROOT", root), patch("builtins.print"),
                      patch("builtins.input", return_value="My synthetic answer.")):
                    engine.run_interview("Junior Analyst", RESUME, self.resume, self.settings, 3, 1, "technical")
                folder = next(root.glob("poc_outputs/*"))
                terminal = json.loads((folder / "transcript.json").read_text(encoding="utf-8"))
                self.assertEqual(web_calls, [call["body"] for call in FakeModel.calls])
                self.assertEqual(self.saved()["turns"], terminal["turns"])
                self.assertEqual(self.record().meta["summary"], (folder / "summary.md").read_text(encoding="utf-8"))

    def test_refresh_shows_the_same_question_without_model_calls(self):
        first = self.start()
        calls = len(FakeModel.calls)
        for _ in range(3):
            self.assertEqual(self.state(), first)
        self.assertEqual(self.api("POST", "/api/next")[1], first)
        self.assertEqual(self.api("POST", "/api/start")[1], first)
        self.assertEqual((len(FakeModel.calls), len(self.saved()["turns"])), (calls, 1))

    def test_interview_resumes_after_a_server_restart(self):
        self.start()
        _, second = self.answer(1, "First synthetic answer.")
        self.open_app()
        self.assertEqual(self.state()["question"], second["question"])
        _, third = self.answer(2)
        self.assertEqual(third["question"]["number"], 3)
        self.assertEqual(self.saved()["turns"][0]["answer"], "First synthetic answer.")

    def test_finished_interview_stays_finished(self):
        self.finish()
        calls = len(FakeModel.calls)
        for path in ("/api/start", "/api/next"):
            self.assertEqual(self.api("POST", path)[1]["status"], "completed")
        self.assertTrue(self.answer(1, "Changed my mind.")[1]["duplicate"])
        self.assertEqual(self.saved()["turns"][0]["answer"], "My synthetic answer.")
        self.assertEqual(len(FakeModel.calls), calls)

    def test_hr_picks_the_mode(self):
        self.token = self.new_link("hr")
        self.start()
        self.assertEqual({topic["type"] for topic in self.saved()["plan"]["topics"]}, {"hr"})

    # Double submit

    def test_repeated_submit_keeps_the_first_answer(self):
        self.start()
        _, first = self.answer(1, "First answer.")
        calls = len(FakeModel.calls)
        status, second = self.answer(1, "Different answer from another tab.")
        self.assertEqual((status, second["duplicate"]), (200, True))
        self.assertEqual(second["question"], first["question"])
        self.assertEqual(self.saved()["turns"][0]["answer"], "First answer.")
        self.assertEqual((len(FakeModel.calls), len(self.saved()["turns"])), (calls, 2))

    def gated_model(self):
        """Replace the model call with one that waits, so tests can act while the model is 'thinking'."""
        entered, release, calls = threading.Event(), threading.Event(), []

        def slow(settings, messages):
            calls.append(messages)
            entered.set()
            self.assertTrue(release.wait(10))
            return "What happened next?"
        patcher = patch.object(engine, "call_model", slow)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(release.set)
        return entered, release, calls

    def test_simultaneous_submits_make_one_model_call(self):
        self.start()
        entered, release, calls = self.gated_model()
        results = []
        first = threading.Thread(target=lambda: results.append(self.answer(1, "First answer.")))
        first.start()
        self.assertTrue(entered.wait(10))
        # The answer is already saved while the model is still working.
        self.assertEqual(self.saved()["turns"][0]["answer"], "First answer.")
        self.assertEqual(self.state()["step"], "thinking")
        _, second = self.answer(1, "Second click.")
        self.assertEqual((second["duplicate"], second["step"]), (True, "thinking"))
        self.assertEqual(self.api("POST", "/api/next")[1]["step"], "thinking")
        release.set()
        first.join(10)
        self.assertEqual(results[0][1]["question"]["number"], 2)
        self.assertEqual((len(calls), len(self.saved()["turns"])), (1, 2))
        self.assertEqual(self.saved()["turns"][0]["answer"], "First answer.")

    def test_double_click_on_start_plans_once(self):
        entered, release, calls = self.gated_model()
        first = threading.Thread(target=self.api, args=("POST", "/api/start"))
        first.start()
        self.assertTrue(entered.wait(10))
        self.assertEqual(self.api("POST", "/api/start")[1]["step"], "thinking")
        release.set()
        first.join(10)
        self.assertEqual((len(calls), len(self.saved()["turns"])), (2, 1))  # One plan and one question.

    def test_late_result_is_dropped_after_the_lease_is_lost(self):
        self.start()
        entered, release, _ = self.gated_model()
        slow = threading.Thread(target=self.answer, args=(1,))
        slow.start()
        self.assertTrue(entered.wait(10))
        with self.store.edit(hash_token(self.token)) as record:  # The lease ran out and another request took over.
            record.lease_id = "someone-else"
        release.set()
        slow.join(10)
        self.assertEqual(len(self.saved()["turns"]), 1)

    # Answers

    def test_answer_cap(self):
        self.start()
        _, state = self.answer(1, "a" * 4000)
        self.assertFalse(state["truncated"])
        _, state = self.answer(2, "b" * 4001)
        self.assertTrue(state["truncated"])
        first, second = self.saved()["turns"][:2]
        self.assertEqual((len(first["answer"]), "answer_truncated_from" in first), (4000, False))
        self.assertEqual((second["answer"], second["answer_truncated_from"]), ("b" * 4000, 4001))
        self.assertNotIn("b" * 4001, json.dumps(FakeModel.calls[-1]["body"]))

    def test_bad_answers_change_nothing(self):
        self.start()
        cases = [({"number": 1, "answer": "  \n "}, 400, "empty_answer"),
                 ({"number": 1, "answer": 5}, 400, "bad_request"),
                 ({"number": True, "answer": "x"}, 400, "bad_request"),
                 ({"answer": "x"}, 400, "bad_request"), (["x"], 400, "bad_request"),
                 ({"number": 0, "answer": "x"}, 409, "wrong_question"),
                 ({"number": 2, "answer": "x"}, 409, "wrong_question"),
                 ({"number": 1, "answer": "x" * (web_app.MAX_BODY_BYTES + 1)}, 413, "too_large")]
        calls = len(FakeModel.calls)
        for body, expected, code in cases:
            with self.subTest(code=code, body=str(body)[:40]):
                status, result = self.api("POST", "/api/answer", body)
                self.assertEqual((status, result["error"]), (expected, code))
        self.assertIsNone(self.saved()["turns"][0]["answer"])
        self.assertEqual(len(FakeModel.calls), calls)

    def test_done_is_an_ordinary_answer_on_the_web(self):
        self.start()
        _, state = self.answer(1, "done")
        self.assertEqual((state["status"], self.saved()["turns"][0]["answer"]), ("in_progress", "done"))

    # [[NEXT_TOPIC]]

    def test_next_topic_skips_follow_ups_but_never_openings(self):
        FakeModel.mode = "next_topic"
        self.finish()
        self.assertEqual([(turn["topic_id"], turn["kind"]) for turn in self.saved()["turns"]],
                         [("T1", "opening"), ("T2", "opening"), ("T3", "opening")])

    def test_next_topic_marker_is_never_shown(self):
        for mode in ("marker_text", "always_marker", "opening_marker_retry"):
            with self.subTest(mode=mode):
                FakeModel.mode = mode
                self.token = self.new_link()
                self.finish()
                questions = [turn["question"] for turn in self.saved()["turns"]]
                self.assertEqual(len(questions), 3 if mode != "opening_marker_retry" else 6)
                self.assertFalse(any(engine.NEXT_TOPIC in question for question in questions))

    # Failure and recovery

    def test_model_error_keeps_the_answer_and_can_be_retried(self):
        self.start()
        FakeModel.mode = "unauthorized"
        status, error = self.answer(1, "Keep this answer.")
        self.assertEqual((status, error["error"]), (502, "try_again"))
        self.assertNotIn("POC_API_KEY", error["message"])  # Setup hints are for the log, not the candidate.
        self.assertEqual(self.saved()["turns"][0]["answer"], "Keep this answer.")
        self.assertEqual(self.state()["step"], "ready")
        FakeModel.mode = "normal"
        status, state = self.api("POST", "/api/next")
        self.assertEqual((status, state["question"]["number"]), (200, 2))

    def test_failed_start_can_be_retried(self):
        FakeModel.mode = "unauthorized"
        self.assertEqual(self.api("POST", "/api/start")[0], 502)
        FakeModel.mode = "normal"
        self.assertEqual(self.api("POST", "/api/next")[1]["question"]["number"], 1)

    def test_crash_during_the_model_call_recovers_when_the_lease_ends(self):
        self.start()
        with self.store.edit(hash_token(self.token)) as record:  # As left by a server that stopped mid-call.
            engine.record_answer(record.data["turns"][0], "Saved before the crash.")
            record.lease_id, record.lease_until = "stopped-server", time.time() + web_app.LEASE_SECONDS
        self.open_app()
        self.assertEqual(self.state()["step"], "thinking")
        with self.later(web_app.LEASE_SECONDS + 1):
            self.assertEqual(self.state()["step"], "ready")
            self.assertEqual(self.api("POST", "/api/next")[1]["question"]["number"], 2)

    def test_unexpected_error_hides_details_and_frees_the_session(self):
        self.start()
        with patch.object(engine, "next_turn", side_effect=RuntimeError("internal detail")):
            status, error = self.answer(1)
        self.assertEqual((status, error["error"]), (500, "server_error"))
        self.assertNotIn("internal detail", json.dumps(error))
        self.assertEqual(self.state()["step"], "ready")

    def test_store_rolls_back_when_an_edit_fails(self):
        with self.assertRaises(RuntimeError):
            with self.store.edit(hash_token(self.token)) as record:
                record.data["status"] = "changed"
                raise RuntimeError("stop")
        self.assertEqual(self.saved()["status"], "not_started")

    # Command line

    def test_link_command_creates_a_usable_link(self):
        output = []
        arguments = ["web_app.py", "link", "--role", "Junior Analyst", "--resume", str(RESUME), "--mode", "hr"]
        with (patch.dict(os.environ, {"WEB_DB_PATH": str(self.tmp / "cli.db")}), patch("sys.argv", arguments),
              patch("builtins.print", side_effect=lambda *args, **kwargs: output.append(args[0]))):
            self.assertEqual(web_app.main(), 0)
        link = output[0].splitlines()[1]
        self.assertTrue(link.startswith("http://127.0.0.1:8000/#"), link)
        session = SessionStore(self.tmp / "cli.db").load(hash_token(link.split("#")[1])).data
        self.assertEqual((session["mode"], session["status"], session["candidate"]["resume_file"]),
                         ("hr", "not_started", RESUME.name))


class FinishTests(WebCase):
    """P2-S2: invites, expiry, endings and Business Central sync."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bc_server = HTTPServer(("127.0.0.1", 0), FakeBusinessCentral)
        threading.Thread(target=cls.bc_server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.bc_server.shutdown()
        cls.bc_server.server_close()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        FakeBusinessCentral.calls.clear()
        FakeBusinessCentral.mode = "sandbox_shape"  # The response shape recorded from the real sandbox.
        FakeBusinessCentral.remote_status = "Not Started"
        FakeBusinessCentral.remote_session = "00000000-0000-0000-0000-000000000000"
        FakeBusinessCentral.remote_sync_note = ""
        here = SimpleNamespace(bc_base=f"http://127.0.0.1:{self.bc_server.server_port}")
        os.environ.update(terminal_tests.ScreeningPocTests.bc_environment(here), BC_FIELD_SYNC_MESSAGE="syncNote")
        self.token = self.bc_link()

    def bc_link(self, **options):
        return self.new_link(application_no=FakeBusinessCentral.application_no, **options)

    def service(self, path, body=None, key=SERVICE_KEY):
        response = self.app.test_client().post(path, json=body, headers={"Authorization": f"Bearer {key}"})
        return response.status_code, response.get_json()

    def sweep(self):
        status, result = self.service("/api/sweep")
        self.assertEqual(status, 200, result)
        return {name: count for name, count in result.items() if count}

    def statuses(self):
        return [call["payload"]["syncStatus"] for call in FakeBusinessCentral.calls if call["method"] == "PATCH"]

    def streams(self, name):
        return [call["content"].decode("utf-8") for call in FakeBusinessCentral.calls if call.get("stream") == name]

    def writes(self):
        return [call for call in FakeBusinessCentral.calls if call["method"] != "GET"]

    def invite_body(self, **changes):
        return {"application_no": FakeBusinessCentral.application_no, "role": "Junior Analyst", "mode": "hr",
                "resume_base64": base64.b64encode(PDF_RESUME.read_bytes()).decode("ascii"), **changes}

    # Invites

    def test_service_calls_need_the_service_key(self):
        for path in ("/api/invites", "/api/sweep"):
            for key in ("", "wrong", self.token, SERVICE_KEY + "x"):
                with self.subTest(path=path, key=key[:5]):
                    self.assertEqual(self.service(path, {}, key)[0], 401)
            app = web_app.create_app(self.store, self.settings)  # No key configured.
            response = app.test_client().post(path, json={}, headers={"Authorization": "Bearer "})
            self.assertEqual((response.status_code, response.get_json()["error"]), (503, "not_configured"))
        self.assertEqual(self.api("GET", "/api/state", token=SERVICE_KEY)[0], 404)

    @unittest.skipUnless(pypdf, "pypdf not installed")
    def test_invite_creates_a_seven_day_link(self):
        status, result = self.service("/api/invites", self.invite_body())
        self.assertEqual((status, sorted(result)), (201, ["expires_at", "link"]))
        self.assertEqual(self.state()["status"], "closed")  # The earlier, unused link is replaced.
        self.token = result["link"].split("#")[1]
        self.assertEqual(self.state()["expires_at"], result["expires_at"])
        self.assertAlmostEqual(self.record().expires_at - time.time(), 7 * 24 * 3600, delta=60)
        session = self.saved()
        self.assertEqual((session["schema"], session["mode"], session["bc_application_no"], session["status"]),
                         (engine.BC_SCHEMA, "hr", FakeBusinessCentral.application_no, "not_started"))
        self.assertIn("Junior Data Analyst", session["candidate"]["resume_text"])
        self.assertEqual((FakeModel.calls, FakeBusinessCentral.calls), ([], []))  # Nothing is contacted.

    def test_bad_invites_change_nothing(self):
        cases = [({"application_no": " "}, 400), ({"application_no": 5}, 400), ({"application_no": "A\nB"}, 400),
                 ({"role": ""}, 400), ({"role": "x" * 201}, 400), ({"mode": "casual"}, 400),
                 ({"overwrite": "yes"}, 400), ({"resume_base64": "not base64!"}, 400),
                 ({"resume_base64": base64.b64encode(b"not a pdf").decode()}, 422),
                 ({"resume_base64": "A" * (web_app.MAX_INVITE_BYTES + 1)}, 413)]
        for changes, expected in cases:
            with self.subTest(changes=str(changes)[:40]):
                self.assertEqual(self.service("/api/invites", self.invite_body(**changes))[0], expected)
        self.assertEqual(self.service("/api/invites", ["x"])[0], 400)
        self.assertEqual(self.state()["status"], "not_started")  # The earlier link still works.

    @unittest.skipUnless(pypdf, "pypdf not installed")
    def test_started_or_finished_interviews_are_replaced_only_on_purpose(self):
        self.start()
        first = self.token
        self.assertEqual(self.service("/api/invites", self.invite_body())[1]["error"], "interview_exists")
        self.assertEqual(self.answer(1)[1]["question"]["number"], 2)
        self.assertEqual(self.api("POST", "/api/finish")[1]["status"], "completed")
        self.assertEqual(self.service("/api/invites", self.invite_body())[0], 409)
        status, result = self.service("/api/invites", self.invite_body(overwrite=True))
        self.assertEqual(status, 201)
        self.assertEqual(self.state()["status"], "closed")
        self.assertEqual(self.sweep(), {})  # The replaced interview is never synced.
        self.assertEqual(self.api("POST", "/api/complete", token=first), (200, {"ok": True}))
        self.assertEqual((self.statuses(), self.review_calls()), (["In Progress"], 0))

    def test_reinvite_during_a_model_call_drops_the_old_result(self):
        self.start()
        entered, release = threading.Event(), threading.Event()

        def slow(settings, messages):
            entered.set()
            release.wait(10)
            return "Late question?"
        with patch.object(engine, "call_model", slow):
            worker = threading.Thread(target=self.answer, args=(1,))
            worker.start()
            self.assertTrue(entered.wait(10))
            new = self.bc_link(overwrite=True)
            release.set()
            worker.join(10)
        self.assertEqual((self.state()["status"], len(self.saved()["turns"])), ("closed", 1))
        self.assertEqual(self.api("GET", "/api/state", token=new)[1]["status"], "not_started")

    # Expiry

    def test_never_opened_link_expires_without_touching_bc(self):
        with self.later(web_app.LINK_SECONDS + 1):
            self.assertEqual(self.state(), {"status": "expired", "role": "Junior Analyst"})
            self.assertEqual(self.api("POST", "/api/start")[1]["status"], "expired")
            self.assertEqual(self.sweep(), {})
        self.assertEqual((FakeBusinessCentral.calls, FakeModel.calls), ([], []))
        self.assertEqual(self.saved()["status"], "not_started")

    def test_resume_works_until_expiry_and_not_after(self):
        self.start()
        with self.later(web_app.LINK_SECONDS - 60):
            self.assertEqual(self.answer(1, "In time.")[1]["question"]["number"], 2)
        calls = len(FakeModel.calls)
        with self.later(web_app.LINK_SECONDS + 1):
            status, state = self.answer(2, "Too late.")
            self.assertEqual((status, state["status"], state["duplicate"]), (200, "expired", False))
            self.assertEqual(self.api("POST", "/api/next")[1]["status"], "expired")
            self.assertEqual(self.api("POST", "/api/finish")[1]["status"], "expired")
        self.assertEqual([turn["answer"] for turn in self.saved()["turns"]], ["In time.", None])
        self.assertEqual(len(FakeModel.calls), calls)

    # Endings

    def test_completed_interview_is_reviewed_and_synced(self):
        self.finish()
        self.api("POST", "/api/complete")
        self.assertEqual(self.statuses(), ["In Progress", "Completed"])
        self.assertEqual(self.streams("summaryStream"),
                         [f"# Review summary\n\nInterview mode: technical\n\n{REVIEW_TEXT}\n"])
        transcript = json.loads(self.streams("transcriptStream")[0])
        self.assertEqual((transcript["schema"], transcript["bc_application_no"], transcript["session_id"]),
                         (engine.BC_SCHEMA, FakeBusinessCentral.application_no, FakeBusinessCentral.remote_session))
        self.assertEqual(len(transcript["turns"]), 6)
        sent = json.dumps(transcript)
        for hidden in ("resume_text", "bc_sync", "overwrite", "attempts", self.token, self.resume[:40]):
            self.assertNotIn(hidden, sent)
        self.assertEqual((self.record().meta["outcome"], self.state()["finish_pending"]), ("done", False))
        writes = len(self.writes())
        self.api("POST", "/api/complete")
        self.assertEqual((self.sweep(), len(self.writes()), self.review_calls()), ({}, writes, 1))

    def test_finish_early(self):
        for answers, status, reviews in ((2, "Completed", 1), (0, "Skipped", 0)):
            with self.subTest(answers=answers):
                FakeBusinessCentral.calls.clear()
                FakeModel.calls.clear()
                self.token = self.bc_link(overwrite=True)
                self.start()
                for number in range(1, answers + 1):
                    self.answer(number)
                self.assertEqual(self.api("POST", "/api/finish")[1]["status"], "completed")
                calls = len(FakeModel.calls)
                status_code, state = self.answer(answers + 1, "After finishing.")
                self.assertEqual((state["status"], state["duplicate"]), ("completed", False))
                self.assertIsNone(self.saved()["turns"][-1]["answer"])
                self.assertEqual(len(FakeModel.calls), calls)
                self.api("POST", "/api/complete")
                self.assertEqual(self.statuses(), ["In Progress", status])
                self.assertEqual((self.review_calls(), self.saved()["status"]), (reviews, "user_finished"))

    def test_finish_before_the_first_question_is_refused(self):
        self.assertEqual(self.api("POST", "/api/finish")[1]["status"], "not_started")
        FakeModel.mode = "unauthorized"
        self.api("POST", "/api/start")
        self.assertEqual(self.api("POST", "/api/finish")[1]["error"], "not_ready")

    def test_abandoned_interviews(self):
        for answers, reviews in ((2, 1), (0, 0)):
            with self.subTest(answers=answers):
                FakeBusinessCentral.calls.clear()
                FakeModel.calls.clear()
                self.token = self.bc_link(overwrite=True)
                self.start()
                for number in range(1, answers + 1):
                    self.answer(number)
                self.assertEqual(self.sweep(), {})  # Not before the link expires.
                with self.later(web_app.LINK_SECONDS + 1):
                    self.assertEqual(self.sweep(), {"closed": 1, "done": 1})
                    self.assertEqual(self.sweep(), {})
                    self.assertEqual(self.state()["status"], "expired")
                self.assertEqual(self.statuses(), ["In Progress", "Skipped"])
                self.assertEqual((self.review_calls(), self.saved()["status"]), (reviews, "interrupted"))
                summary = self.streams("summaryStream")[0]
                self.assertEqual("did not finish this interview before the link expired. Questions answered: 2."
                                 in summary and REVIEW_TEXT in summary, bool(answers), summary)

    def test_local_link_without_application_is_reviewed_but_not_synced(self):
        self.token = self.new_link()
        self.finish()
        self.assertEqual(self.sweep(), {"done": 1})
        self.assertIn(REVIEW_TEXT, self.record().meta["summary"])
        self.assertEqual((FakeBusinessCentral.calls, self.saved()["schema"]), ([], engine.SCHEMA))

    # Rerun guard

    def test_guard_blocks_at_start(self):
        FakeBusinessCentral.remote_status = "Completed"
        FakeBusinessCentral.remote_session = FakeBusinessCentral.other_session
        self.assertEqual(self.api("POST", "/api/start")[1], {"status": "closed", "role": "Junior Analyst"})
        self.assertEqual((FakeModel.calls, self.writes(), self.sweep()), ([], [], {}))
        self.token = self.bc_link(overwrite=True)
        self.finish()
        self.api("POST", "/api/complete")
        self.assertEqual(self.statuses(), ["In Progress", "Completed"])

    def test_guard_blocks_at_the_final_sync(self):
        FakeBusinessCentral.mode = "completed_after_setup"
        self.finish()
        writes = len(self.writes())
        self.assertEqual(self.sweep(), {"blocked": 1})
        self.assertEqual(len(self.writes()), writes)  # Not even an Error status.
        with self.later(web_finish.RETRY_SECONDS + 1):
            self.assertEqual(self.sweep(), {})

    # Failure and recovery

    def test_failed_sync_is_retried_without_a_second_review(self):
        self.finish()
        FakeBusinessCentral.mode = "summary_conflict"
        self.assertEqual(self.api("POST", "/api/complete"), (200, {"ok": True}))  # The candidate sees no error.
        self.assertEqual(FakeBusinessCentral.remote_status, "Error")
        self.assertTrue(FakeBusinessCentral.remote_sync_note.startswith("Sync failed:"))
        FakeBusinessCentral.mode = "sandbox_shape"
        self.assertEqual(self.sweep(), {})  # Too soon.
        self.open_app()  # A restart in between changes nothing.
        with self.later(web_finish.RETRY_SECONDS + 1):
            self.assertEqual(self.sweep(), {"done": 1})
        self.assertEqual((FakeBusinessCentral.remote_status, FakeBusinessCentral.remote_sync_note), ("Completed", ""))
        self.assertEqual((self.review_calls(), self.saved()["bc_sync"]["source"]), (1, "resync"))

    def test_failed_review_is_retried(self):
        self.finish()
        FakeModel.mode = "review_unauthorized"
        self.assertEqual(self.sweep(), {"retry": 1})
        self.assertEqual(FakeBusinessCentral.remote_status, "Error")
        self.assertIn("review summary could not be generated", FakeBusinessCentral.remote_sync_note)
        FakeModel.mode = "normal"
        with self.later(web_finish.RETRY_SECONDS + 1):
            self.assertEqual(self.sweep(), {"done": 1})
        self.assertEqual(FakeBusinessCentral.remote_status, "Completed")
        self.assertIn(REVIEW_TEXT, self.streams("summaryStream")[-1])

    def test_retries_stop_after_the_limit(self):
        self.finish()
        FakeBusinessCentral.mode = "unauthorized"
        with self.store.edit(hash_token(self.token)) as record:
            record.meta["attempts"] = web_finish.MAX_ATTEMPTS - 1
        self.assertEqual(self.sweep(), {"gave_up": 1})
        with self.later(web_finish.RETRY_SECONDS + 1):
            self.assertEqual(self.sweep(), {})
        self.assertEqual(len(self.saved()["turns"]), 6)  # The answers are kept.

    def test_bc_outage_at_start_does_not_stop_the_interview(self):
        FakeBusinessCentral.mode = "unauthorized"
        self.finish()
        self.assertEqual(self.writes(), [])
        FakeBusinessCentral.mode = "sandbox_shape"
        self.assertEqual(self.sweep(), {"done": 1})
        self.assertEqual(self.statuses(), ["Completed"])

    def test_server_stopped_during_the_sync_recovers(self):
        class ServerStopped(BaseException):
            """Unlike an Exception, nothing in the app handles this, as when the process is killed."""
        self.finish()
        with patch.object(bc_client.BCClient, "put_summary", side_effect=ServerStopped):
            with self.assertRaises(ServerStopped):
                web_finish.finish_session(self.store, self.settings, hash_token(self.token))
        self.assertEqual((len(self.streams("transcriptStream")), FakeBusinessCentral.remote_status),
                         (1, "In Progress"))
        self.open_app()
        self.assertEqual(self.sweep(), {"still_due": 1})  # The stopped attempt still holds its lease.
        with self.later(web_finish.LEASE_SECONDS + 1):
            self.assertEqual(self.sweep(), {"done": 1})
        self.assertEqual((FakeBusinessCentral.remote_status, self.review_calls()), ("Completed", 1))

    def test_simultaneous_finish_requests_sync_once(self):
        self.finish()
        entered, release = threading.Event(), threading.Event()
        original = engine.generate_review

        def slow(*args):
            entered.set()
            release.wait(10)
            return original(*args)
        with patch.object(engine, "generate_review", slow):
            first = threading.Thread(target=self.api, args=("POST", "/api/complete"))
            first.start()
            self.assertTrue(entered.wait(10))
            self.api("POST", "/api/complete")
            self.assertEqual(self.sweep(), {"still_due": 1})
            release.set()
            first.join(10)
        self.assertEqual((self.statuses(), self.review_calls()), (["In Progress", "Completed"], 1))

    def test_one_bad_session_does_not_stop_the_sweep(self):
        self.finish()
        self.token = self.new_link()
        self.finish()
        with patch.object(web_finish, "sync", side_effect=RuntimeError("synthetic")):
            self.assertEqual(self.sweep(), {"retry": 1, "done": 1})

    # Upgrade and command line

    def test_p2_s1_database_is_upgraded_in_place(self):
        path, now = self.tmp / "old.db", time.time()
        old = web_app.new_session("Junior Analyst", RESUME.name, self.resume, "technical")
        connection = sqlite3.connect(path)
        connection.execute("CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, data TEXT NOT NULL, lease_id TEXT, "
                           "lease_until REAL NOT NULL DEFAULT 0, created_at REAL NOT NULL, updated_at REAL NOT NULL)")
        connection.execute("INSERT INTO sessions (token_hash, data, created_at, updated_at) VALUES (?, ?, ?, ?)",
                           (hash_token(self.token), json.dumps(old), now, now))
        connection.commit()
        connection.close()
        for _ in range(2):  # Opening an upgraded file again is harmless.
            self.store = SessionStore(path)
        self.app = web_app.create_app(self.store, self.settings, SERVICE_KEY)
        self.assertAlmostEqual(self.record().expires_at, now + web_app.LINK_SECONDS, delta=1)
        self.assertEqual(self.finish()["status"], "completed")

    def command(self, *arguments):
        output = io.StringIO()
        with (patch.dict(os.environ, {"WEB_DB_PATH": str(self.tmp / "sessions.db")}),
              patch("sys.argv", ["web_app.py", *arguments]), patch("sys.stdout", output)):
            return web_app.main(), output.getvalue()

    def test_link_and_sweep_commands(self):
        arguments = ("link", "--role", "Junior Analyst", "--resume", str(RESUME), "--bc-app-no",
                     FakeBusinessCentral.application_no)
        self.start()
        self.assertEqual(self.command(*arguments)[0], 1)
        self.assertIn("--bc-overwrite", self.notices.getvalue())
        code, output = self.command(*arguments, "--bc-overwrite", "--valid-minutes", "5")
        self.assertEqual(code, 0)
        self.token = output.split("#")[1].split()[0]
        self.finish()
        model = {"POC_API_BASE": self.settings["endpoint"].removesuffix("/responses"), "POC_WIRE_API": "responses",
                 "POC_MODEL": "test-model"}
        with patch.dict(os.environ, model):
            code, output = self.command("sweep")
        self.assertEqual((code, output), (0, "closed: 0, done: 1, retry: 0, blocked: 0, gave_up: 0, still_due: 0\n"))
        self.assertEqual(FakeBusinessCentral.remote_status, "Completed")

    def test_service_settings(self):
        self.assertEqual(web_app.service_settings(8000), ("", "http://127.0.0.1:8000"))
        good = {"WEB_SERVICE_KEY": SERVICE_KEY, "WEB_PUBLIC_URL": "https://interviews.example/"}
        with patch.dict(os.environ, good):
            self.assertEqual(web_app.service_settings(8000), (SERVICE_KEY, "https://interviews.example"))
        for bad in ({"WEB_SERVICE_KEY": "short"}, {"WEB_PUBLIC_URL": "http://interviews.example"},
                    {"WEB_PUBLIC_URL": "https://interviews.example/#x"}, {"WEB_PUBLIC_URL": "interviews.example"}):
            with self.subTest(bad=bad), patch.dict(os.environ, bad), self.assertRaises(engine.PocError):
                web_app.service_settings(8000)


if __name__ == "__main__":
    unittest.main()
