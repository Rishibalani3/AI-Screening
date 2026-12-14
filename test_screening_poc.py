"""Local behaviour checks for screening_poc.py with a fake model server (no network, synthetic data).

Run from the repository folder:  python -m unittest -v test_screening_poc
PDF checks run only when the optional pypdf package is installed (requirements-pdf.txt).
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

try:
    import pypdf
except ImportError:
    pypdf = None

HERE = Path(__file__).resolve().parent
RESUME = HERE / "test_resumes" / "sample_resume.md"
PDF_RESUME = HERE / "test_resumes" / "sample_resume_data_analyst.pdf"
ANSWERS = "My synthetic answer.\n" * 20
REVIEW_TEXT = ("## Quick takeaway\nAnswers gave concrete examples; one topic stayed thin.\n\n"
               "## Evidence by topic\n- **Data cleaning (Q1, Q2):** Described a fix; impact unverified.\n\n"
               "## Suggested follow-up\n- Ask for one measurable result.")
REVIEW_HEADINGS = ("## Quick takeaway", "## Evidence by topic", "## Suggested follow-up")
PLAN = {"topics": [
    {"name": "Data cleaning", "type": "technical", "resume_evidence": "duplicate records", "why_relevant": "quality"},
    {"name": "data cleaning", "type": "technical", "resume_evidence": "duplicate topic", "why_relevant": "dropped"},
    {"name": "Team communication", "type": "hr", "resume_evidence": "presented findings", "why_relevant": "teamwork"},
    {"name": "Testing", "type": "unknown-label", "resume_evidence": "unit tests", "why_relevant": "quality"},
    {"name": "Extra topic", "type": "hr", "resume_evidence": "beyond the limit", "why_relevant": "dropped"},
]}


class FakeModel(BaseHTTPRequestHandler):
    """OpenAI-compatible stand-in. `mode`: normal | next_topic | bad_plan | redirect | unauthorized."""

    calls = []
    mode = "normal"

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeModel.calls.append({"path": self.path, "headers": dict(self.headers), "body": body})
        if self.mode == "redirect":
            self.send_response(307)
            self.send_header("Location", "http://127.0.0.1:9/elsewhere")
            self.end_headers()
            return
        if self.mode == "unauthorized":
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b'{"error": "provider-only detail"}')
            return
        messages = body.get("input") or body.get("messages")
        system, last = messages[0]["content"], messages[-1]["content"]
        if system.startswith("Plan"):
            text = "not json" if self.mode == "bad_plan" else "```json\n" + json.dumps(PLAN) + "\n```"
        elif system.startswith("Write a scannable review"):
            text = REVIEW_TEXT
        elif self.mode == "next_topic" and "follow-up" in last:
            text = "[[NEXT_TOPIC]]"
        else:
            text = "Tell me about a concrete example?"
        if self.path.endswith("/responses"):
            result = {"status": "completed", "output": [
                {"type": "reasoning", "summary": []},
                {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]},
            ]}
        else:
            result = {"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}
        data = json.dumps(result).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class ScreeningPocTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeModel)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeModel.calls.clear()
        FakeModel.mode = "normal"
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        shutil.copy(HERE / "screening_poc.py", self.tmp)  # Outputs go to the temp copy, not the repo.

    def run_poc(self, *args, answers=ANSWERS, resume=RESUME, **env):
        environ = {k: v for k, v in os.environ.items() if not k.startswith("POC_")}
        environ.update(POC_API_BASE=self.base, POC_MODEL="test-model", POC_API_KEY="test-key-123",
                       PYTHONIOENCODING="utf-8")
        environ.update(env)
        before = set((self.tmp / "poc_outputs").glob("*/transcript.json"))
        done = subprocess.run(
            [sys.executable, str(self.tmp / "screening_poc.py"), "--role", "Junior Analyst",
             "--resume", str(resume), *args],
            input=answers, capture_output=True, text=True, encoding="utf-8", env=environ, timeout=60,
        )
        output = done.stdout + done.stderr
        found = sorted(set((self.tmp / "poc_outputs").glob("*/transcript.json")) - before)  # This run only.
        transcript = json.loads(found[-1].read_text(encoding="utf-8")) if found else None
        summary = found[-1].with_name("summary.md").read_text(encoding="utf-8") if found else ""
        self.assertNotIn("test-key-123", output)
        return done.returncode, output, transcript, summary

    def test_responses_wire_and_custom_header_cover_planned_topics(self):
        code, output, t, summary = self.run_poc(
            POC_WIRE_API="responses", POC_API_KEY_HEADER="Ocp-Apim-Subscription-Key")
        self.assertEqual(code, 0, output)
        self.assertEqual((t["schema"], t["status"], t["mode"]), ("screening-session/0.3", "completed", "technical"))
        self.assertEqual([x["name"] for x in t["plan"]["topics"]], ["Data cleaning", "Team communication", "Testing"])
        self.assertEqual([(x["topic_id"], x["kind"]) for x in t["turns"]],
                         [(f"T{n}", k) for n in (1, 2, 3) for k in ("opening", "follow_up")])
        self.assertEqual(t["candidate"]["resume_file"], "sample_resume.md")
        self.assertNotIn(str(HERE), json.dumps(t))
        self.assertIn("## Evidence by topic", summary)
        self.assertEqual(len(FakeModel.calls), 8)  # plan + 6 questions + review
        for call in FakeModel.calls:
            self.assertTrue(call["path"].endswith("/v1/responses"))
            self.assertEqual(call["headers"].get("Ocp-Apim-Subscription-Key"), "test-key-123")
            self.assertNotIn("Authorization", call["headers"])
            self.assertIs(call["body"]["store"], False)

    def test_chat_completions_default_uses_bearer(self):
        code, output, t, _ = self.run_poc()
        self.assertEqual(code, 0, output)
        call = FakeModel.calls[0]
        self.assertTrue(call["path"].endswith("/v1/chat/completions"))
        self.assertEqual(call["headers"].get("Authorization"), "Bearer test-key-123")
        self.assertIn("messages", call["body"])

    def test_next_topic_skips_remaining_follow_ups(self):
        FakeModel.mode = "next_topic"
        code, output, t, _ = self.run_poc("--follow-ups", "2")
        self.assertEqual(code, 0, output)
        self.assertEqual([x["kind"] for x in t["turns"]], ["opening"] * 3)
        self.assertEqual(t["status"], "completed")

    def test_unusable_plan_falls_back_to_one_generic_topic(self):
        FakeModel.mode = "bad_plan"
        code, output, t, _ = self.run_poc()
        self.assertEqual(code, 0, output)
        self.assertEqual((t["plan"]["source"], len(t["plan"]["topics"]), len(t["turns"])), ("fallback", 1, 2))
        self.assertIn("generic topic", output)

    def system_text(self, kind):
        """All system/controller text sent in calls of one kind: plan, interview or review."""
        starts = {"plan": "Plan", "interview": "You are conducting", "review": "Write a scannable review"}[kind]
        texts = []
        for call in FakeModel.calls:
            messages = call["body"].get("input") or call["body"].get("messages")
            if messages[0]["content"].startswith(starts):
                texts += [m["content"] for m in messages if m["role"] == "system"]
        return "\n".join(texts)

    def test_modes_set_topic_types_styles_and_summary(self):
        expected = {"technical": ["technical"] * 3, "hr": ["hr"] * 3, "mixed": ["technical", "hr", "technical"]}
        for mode, types in expected.items():
            with self.subTest(mode=mode):
                FakeModel.calls.clear()
                code, output, t, summary = self.run_poc("--mode", mode)
                self.assertEqual(code, 0, output)
                self.assertEqual((t["schema"], t["mode"]), ("screening-session/0.3", mode))
                self.assertEqual([x["type"] for x in t["plan"]["topics"]], types)
                self.assertIn(f"Interview mode: {mode}", summary)
                self.assertIn(f"Mode: {mode}.", output)
                plan, interview = self.system_text("plan"), self.system_text("interview")
                self.assertEqual("non-technical HR screening themes" in plan, mode == "hr")
                self.assertEqual("stay non-technical" in interview, "hr" in types)
                self.assertEqual("debugging step" in interview, "technical" in types)
                for kind in ("plan", "interview", "review"):  # Guardrails apply in every mode.
                    self.assertRegex(self.system_text(kind), r"protected\s+traits")

    def test_review_prompt_asks_for_scannable_layout_with_guardrails(self):
        code, output, t, summary = self.run_poc("--mode", "hr")
        self.assertEqual(code, 0, output)
        prompt = " ".join(self.system_text("review").split())  # Ignore prompt line wrapping.
        positions = [prompt.find(h) for h in REVIEW_HEADINGS]
        self.assertTrue(all(p >= 0 for p in positions) and positions == sorted(positions), prompt)
        for rule in ("at most 220 words", "One bullet per planned topic", "2-3 short bullets",
                     "distinguish resume claims from interview answers", "never invent evidence",
                     "Mark unanswered or skipped questions as unanswered", "insufficient interview evidence",
                     "Do not score, rank, recommend hiring or rejection", '"culture fit"', "protected traits"):
            self.assertIn(rule, prompt)
        self.assertTrue(summary.startswith("# Review summary\n\nInterview mode: hr\n\n## Quick takeaway"), summary)
        positions = [summary.find(h) for h in REVIEW_HEADINGS]
        self.assertTrue(all(p >= 0 for p in positions) and positions == sorted(positions), summary)

    def test_mode_fallback_topics(self):
        FakeModel.mode = "bad_plan"
        for mode, types in {"technical": ["technical"], "hr": ["hr"], "mixed": ["technical", "hr"]}.items():
            with self.subTest(mode=mode):
                code, output, t, _ = self.run_poc("--mode", mode)
                self.assertEqual(code, 0, output)
                self.assertEqual(t["plan"]["source"], "fallback")
                self.assertEqual([x["type"] for x in t["plan"]["topics"]], types)

    def test_invalid_mode_is_rejected_before_any_call(self):
        code, output, t, _ = self.run_poc("--mode", "sales")
        self.assertEqual((code, t), (2, None), output)
        self.assertIn("invalid choice", output)
        self.assertEqual(FakeModel.calls, [])

    def test_topic_and_follow_up_limits(self):
        code, output, t, _ = self.run_poc("--topics", "1", "--follow-ups", "0")
        self.assertEqual((code, len(t["turns"])), (0, 1), output)
        code, output, _, _ = self.run_poc("--topics", "9")
        self.assertEqual(code, 2, output)

    def test_done_ends_early_and_still_reviews(self):
        code, output, t, summary = self.run_poc(answers="First answer.\ndone\n")
        self.assertEqual((code, t["status"], len(t["turns"])), (0, "user_finished", 2), output)
        self.assertIsNone(t["turns"][1]["answer"])
        self.assertIn("## Quick takeaway", summary)

    def test_end_of_input_saves_progress(self):
        code, output, t, summary = self.run_poc(answers="")
        self.assertEqual((code, t["status"]), (0, "interrupted"), output)
        self.assertIn("saving recorded progress", output)
        self.assertIn("Review transcript.json manually", summary)

    def test_resume_file_errors(self):
        empty = self.tmp / "empty.md"
        empty.write_text("   \n", encoding="utf-8")
        big = self.tmp / "big.txt"
        big.write_text("x" * (2 * 1024 * 1024 + 1), encoding="utf-8")
        other = self.tmp / "resume.docx"
        other.write_text("x", encoding="utf-8")
        cases = [(self.tmp / "missing.md", "not found"), (empty, "no readable text"),
                 (big, "2 MB"), (other, "Supported resume formats")]
        for path, message in cases:
            with self.subTest(path=path.name):
                code, output, t, _ = self.run_poc(resume=path)
                self.assertEqual(code, 1, output)
                self.assertIn(message, output)
        self.assertEqual(FakeModel.calls, [])

    def test_configuration_errors(self):
        cases = [({"POC_WIRE_API": "completions"}, "POC_WIRE_API"),
                 ({"POC_API_KEY_HEADER": "Bad: header"}, "POC_API_KEY_HEADER"),
                 ({"POC_API_BASE": "http://example.com/v1"}, "HTTPS")]
        for env, message in cases:
            with self.subTest(env=env):
                code, output, _, _ = self.run_poc(**env)
                self.assertEqual(code, 1, output)
                self.assertIn(message, output)
        self.assertEqual(FakeModel.calls, [])

    def test_redirect_is_blocked(self):
        FakeModel.mode = "redirect"
        code, output, t, _ = self.run_poc()
        self.assertEqual((code, t["status"], len(FakeModel.calls)), (1, "model_error", 1), output)
        self.assertIn("HTTP 307", output)

    def test_unauthorized_hint_hides_provider_body(self):
        FakeModel.mode = "unauthorized"
        code, output, _, _ = self.run_poc()
        self.assertEqual(code, 1, output)
        self.assertIn("POC_API_KEY_HEADER", output)
        self.assertNotIn("provider-only detail", output)

    @unittest.skipUnless(pypdf, "pypdf not installed")
    def test_text_pdf_resume(self):
        code, output, t, _ = self.run_poc(resume=PDF_RESUME)
        self.assertEqual(code, 0, output)
        self.assertEqual(t["candidate"]["resume_file"], PDF_RESUME.name)
        self.assertIn("Junior Data Analyst", t["candidate"]["resume_text"])

    @unittest.skipUnless(pypdf, "pypdf not installed")
    def test_blank_and_encrypted_pdfs_are_rejected(self):
        blank, locked = self.tmp / "blank.pdf", self.tmp / "locked.pdf"
        writer = pypdf.PdfWriter()
        writer.add_blank_page(width=200, height=200)
        writer.write(blank)
        writer.encrypt("synthetic-password")
        writer.write(locked)
        for path, message in [(blank, "no readable text"), (locked, "unencrypted")]:
            with self.subTest(path=path.name):
                code, output, _, _ = self.run_poc(resume=path)
                self.assertEqual(code, 1, output)
                self.assertIn(message, output)

    @unittest.skipIf(pypdf, "pypdf is installed")
    def test_pdf_without_pypdf_explains_install(self):
        code, output, _, _ = self.run_poc(resume=PDF_RESUME)
        self.assertEqual(code, 1, output)
        self.assertIn("requirements-pdf.txt", output)


if __name__ == "__main__":
    unittest.main()
