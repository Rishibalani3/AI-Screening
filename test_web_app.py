"""Local behaviour checks for the candidate web interview (no external network, synthetic data).

Purpose: cover the P2-S1 rules with the fake model: start, refresh, resume, double submit, the 4,000-character
cap, [[NEXT_TOPIC]], save-before-model, and what the page may see.

Run from the repository folder:  python -m unittest -v test_web_app
"""

from http.server import HTTPServer
import json
import logging
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

import screening_poc as engine
from test_screening_poc import RESUME, FakeModel
import web_app
from web_store import SessionStore, hash_token


class WebAppTests(unittest.TestCase):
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
        self.settings = {"endpoint": f"http://127.0.0.1:{self.server.server_port}/v1/responses",
                         "wire": "responses", "key": "test-key-123", "header": "Authorization",
                         "model": "test-model"}
        self.resume = RESUME.read_text(encoding="utf-8").strip()
        self.open_app()
        self.token = self.new_link()

    def open_app(self):
        """Start the app on the same database file; calling it again simulates a server restart."""
        self.store = SessionStore(self.tmp / "sessions.db")
        self.app = web_app.create_app(self.store, self.settings)

    def new_link(self, mode="technical"):
        url = web_app.create_link(self.store, "http://127.0.0.1:8000", "Junior Analyst", RESUME.name,
                                  self.resume, mode)
        return url.split("#")[1]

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
        return self.store.load(self.token).data

    def finish(self):
        state = self.start()
        while state["status"] == "in_progress":
            _, state = self.answer(state["question"]["number"])
        return state

    # Link and page

    def test_only_the_token_hash_is_stored(self):
        raw = (self.tmp / "sessions.db").read_bytes()
        self.assertNotIn(self.token.encode(), raw)
        self.assertIn(hash_token(self.token).encode(), raw)

    def test_opening_the_link_changes_nothing(self):
        before = (self.tmp / "sessions.db").read_bytes()
        page = self.app.test_client().get("/")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(self.state(), {"status": "not_started", "role": "Junior Analyst"})
        self.assertEqual(self.api("POST", "/api/next")[1]["status"], "not_started")
        self.assertEqual(self.saved()["status"], "not_started")
        self.assertEqual(FakeModel.calls, [])
        self.assertEqual(len(before), len((self.tmp / "sessions.db").read_bytes()))
        page.close()

    def test_unknown_or_missing_token_is_refused_everywhere(self):
        for method, path in (("GET", "/api/state"), ("POST", "/api/start"), ("POST", "/api/next"),
                             ("POST", "/api/answer")):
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
        """Same model requests, in the same order, and the same turns as the terminal script."""
        for mode in ("normal", "next_topic", "marker_text", "opening_marker_retry", "always_marker", "bad_plan"):
            with self.subTest(mode=mode):
                FakeModel.mode = mode
                self.token = self.new_link()
                FakeModel.calls.clear()
                self.assertEqual(self.finish(), {"status": "completed", "role": "Junior Analyst",
                                                 "duplicate": False, "truncated": False})
                web_calls = [call["body"] for call in FakeModel.calls]
                FakeModel.calls.clear()
                root = self.tmp / f"cli-{mode}"
                with (patch.object(engine, "ROOT", root), patch("builtins.print"),
                      patch("builtins.input", return_value="My synthetic answer.")):
                    engine.run_interview("Junior Analyst", RESUME, self.resume, self.settings, 3, 1, "technical")
                terminal = json.loads(next(root.glob("poc_outputs/*/transcript.json")).read_text(encoding="utf-8"))
                self.assertEqual(web_calls, [call["body"] for call in FakeModel.calls][:-1])  # No review yet.
                self.assertEqual(self.saved()["turns"], terminal["turns"])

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
        with self.store.edit(self.token) as record:  # The lease ran out and another request took over.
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
        with self.store.edit(self.token) as record:  # As left by a server that stopped mid-call.
            engine.record_answer(record.data["turns"][0], "Saved before the crash.")
            record.lease_id, record.lease_until = "stopped-server", 4102444800
        self.open_app()
        self.assertEqual(self.state()["step"], "thinking")
        with patch("web_store.time.time", return_value=4102444801):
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
            with self.store.edit(self.token) as record:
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
        session = SessionStore(self.tmp / "cli.db").load(link.split("#")[1]).data
        self.assertEqual((session["mode"], session["status"], session["candidate"]["resume_file"]),
                         ("hr", "not_started", RESUME.name))


if __name__ == "__main__":
    unittest.main()
