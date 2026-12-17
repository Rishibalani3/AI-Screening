"""Local behaviour checks for screening_poc.py with fake model and BC servers (no network, synthetic data).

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
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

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
        if (self.mode == "review_unauthorized"
                and messages[0]["content"].startswith("Write a scannable review")):
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b'{"error": "provider-only detail"}')
            return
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


class FakeBusinessCentral(BaseHTTPRequestHandler):
    """Local stand-in for Entra and the configured BC API; keeps no credentials."""

    calls = []
    mode = "normal"
    application_no = "APP-TEST-001"
    company_id = "00000000-0000-0000-0000-000000000001"

    def log_message(self, *args):
        pass

    @property
    def collection_path(self):
        return (f"/synthetic-tenant/sandbox/api/mockPublisher/mockGroup/v1.0/"
                f"companies({self.company_id})/syntheticScreenings")

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)  # Discard the synthetic client-credentials form.
        if self.path.endswith("/oauth2/v2.0/token"):
            body = json.dumps({"access_token": "mock-token", "expires_in": 3600}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_error(404)

    def do_GET(self):
        FakeBusinessCentral.calls.append({"method": "GET", "path": self.path})
        if self.mode == "unauthorized":
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b"synthetic provider detail")
            return
        if self.mode == "redirect":
            self.send_response(307)
            self.send_header("Location", "http://127.0.0.1:9/elsewhere")
            self.end_headers()
            return
        if not self.path.startswith(self.collection_path):
            self.send_error(404)
            return
        query = parse_qs(urlsplit(self.path).query)
        if query.get("$filter") != ["applicationKey eq 'APP-TEST-001'"]:
            self.send_error(400)
            return
        record_url = f"{self.collection_path}('APP-TEST-001')"
        edit_link = record_url
        if self.mode == "relative_links":
            edit_link = f"companies({self.company_id})/syntheticScreenings('APP-TEST-001')"
        elif self.mode == "absolute_normalized_links":
            company_path = f"companies({self.company_id})"
            alternate_record = "syntheticScreenings%28'APP-TEST-001'%29"
            full_path = record_url.replace(company_path, f"companies({self.company_id.upper()})")
            full_path = full_path.replace("syntheticScreenings('APP-TEST-001')", alternate_record)
            edit_link = f"http://127.0.0.1:{self.server.server_port}{full_path}"
        elif self.mode == "cross_host_edit_link":
            edit_link = "https://attacker.invalid/elsewhere"
        elif self.mode == "traversal_edit_link":
            edit_link = f"companies({self.company_id})/syntheticScreenings('APP-TEST-001')/%2e%2e/elsewhere"
        elif self.mode == "credential_edit_link":
            edit_link = f"http://user:pass@127.0.0.1:{self.server.server_port}{record_url}"
        elif self.mode == "query_edit_link":
            edit_link = record_url + "?unexpected=true"
        elif self.mode == "fragment_edit_link":
            edit_link = record_url + "#unexpected"
        entity = {
            "applicationKey": self.application_no,
            "syncStatus": "In Progress",
            "@odata.etag": 'W/"entity-1"',
            "@odata.editLink": edit_link,
        }
        for stream in ("summaryStream", "transcriptStream"):
            if self.mode != "no_media_etag":
                entity[stream + "@odata.mediaEtag"] = f'"{stream}-1"'
            if self.mode != "no_media_link":
                entity[stream + "@odata.mediaEditLink"] = self.media_link(record_url, stream)
        body = json.dumps({"value": [entity]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("ETag", 'W/"entity-1"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def media_link(self, record_url, stream):
        if self.mode == "relative_links":
            return f"companies({self.company_id})/syntheticScreenings('APP-TEST-001')/{stream}"
        if self.mode == "absolute_normalized_links":
            company_path = f"companies({self.company_id})"
            alternate_record = "syntheticScreenings%28'APP-TEST-001'%29"
            full_path = record_url.replace(company_path, f"companies({self.company_id.upper()})")
            full_path = full_path.replace("syntheticScreenings('APP-TEST-001')", alternate_record)
            return f"http://127.0.0.1:{self.server.server_port}{full_path}/{stream}"
        if self.mode == "cross_host_media_link":
            return "https://attacker.invalid/elsewhere"
        if self.mode == "traversal_media_link":
            return f"companies({self.company_id})/syntheticScreenings('APP-TEST-001')/%252e%252e/elsewhere"
        if self.mode == "credential_media_link":
            return f"http://user:pass@127.0.0.1:{self.server.server_port}{record_url}/{stream}"
        if self.mode == "query_media_link":
            return record_url + f"/{stream}?unexpected=true"
        if self.mode == "fragment_media_link":
            return record_url + f"/{stream}#unexpected"
        return f"http://127.0.0.1:{self.server.server_port}{record_url}/{stream}/$value"

    def do_PATCH(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        stream = next((name for name in ("summaryStream", "transcriptStream") if name in self.path), None)
        if stream:
            FakeBusinessCentral.calls.append({
                "method": "STREAM", "http_method": "PATCH", "path": self.path,
                "if_match": self.headers.get("If-Match"),
                "content_type": self.headers.get("Content-Type"), "stream": stream, "content": body,
            })
            self.send_response(204)
            self.end_headers()
            return
        payload = json.loads(body)
        FakeBusinessCentral.calls.append({
            "method": "PATCH", "path": self.path, "if_match": self.headers.get("If-Match"),
            "payload": payload,
        })
        self.send_response(204)
        self.end_headers()

    def do_PUT(self):
        length = int(self.headers.get("Content-Length", "0"))
        content = self.rfile.read(length)
        stream = next((name for name in ("summaryStream", "transcriptStream") if name in self.path), None)
        FakeBusinessCentral.calls.append({
            "method": "PUT", "path": self.path, "if_match": self.headers.get("If-Match"),
            "content_type": self.headers.get("Content-Type"), "stream": stream, "content": content,
        })
        self.send_response(204)
        self.end_headers()


class ScreeningPocTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeModel)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}/v1"
        cls.bc_server = HTTPServer(("127.0.0.1", 0), FakeBusinessCentral)
        threading.Thread(target=cls.bc_server.serve_forever, daemon=True).start()
        cls.bc_base = f"http://127.0.0.1:{cls.bc_server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.bc_server.shutdown()
        cls.bc_server.server_close()

    def setUp(self):
        FakeModel.calls.clear()
        FakeModel.mode = "normal"
        FakeBusinessCentral.calls.clear()
        FakeBusinessCentral.mode = "normal"
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        shutil.copy(HERE / "screening_poc.py", self.tmp)  # Outputs go to the temp copy, not the repo.
        shutil.copy(HERE / "bc_client.py", self.tmp)

    def run_poc(self, *args, answers=ANSWERS, resume=RESUME, **env):
        environ = {k: v for k, v in os.environ.items() if not k.startswith(("POC_", "BC_"))}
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

    def bc_environment(self):
        return {
            "BC_TENANT_ID": "synthetic-tenant",
            "BC_CLIENT_ID": "synthetic-client",
            "BC_CLIENT_SECRET": "synthetic-only",
            "BC_ENVIRONMENT": "sandbox",
            "BC_COMPANY_ID": FakeBusinessCentral.company_id,
            "BC_API_ROUTE": "api/mockPublisher/mockGroup/v1.0/companies({company_id})/syntheticScreenings",
            "BC_API_BASE": self.bc_base,
            "BC_TOKEN_BASE": self.bc_base + "/authority",
            "BC_FIELD_APP_NO": "applicationKey",
            "BC_FIELD_STATUS": "syncStatus",
            "BC_FIELD_MODE": "screeningMode",
            "BC_FIELD_SESSION_ID": "screeningSessionGuid",
            "BC_FIELD_SUMMARY": "summaryStream",
            "BC_FIELD_TRANSCRIPT": "transcriptStream",
        }

    def test_save_text_retries_transient_windows_replace_lock(self):
        import screening_poc

        destination = self.tmp / "replace-retry.txt"
        original_replace = type(destination).replace
        attempts = []

        def replace_once_locked(source, target):
            attempts.append(None)
            if len(attempts) == 1:
                error = PermissionError("synthetic sharing violation")
                error.winerror = 5
                raise error
            return original_replace(source, target)

        with patch.object(type(destination), "replace", new=replace_once_locked):
            with patch.object(screening_poc.time, "sleep") as sleep:
                screening_poc.save_text(destination, "synthetic output")

        self.assertEqual(len(attempts), 2)
        sleep.assert_called_once_with(0.05)
        self.assertEqual(destination.read_text(encoding="utf-8"), "synthetic output")

    def test_bc_opt_in_uploads_transcript_and_summary_then_final_status(self):
        code, output, transcript, summary = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, **self.bc_environment())
        self.assertEqual(code, 0, output)
        self.assertEqual(transcript["schema"], "screening-session/0.4")
        self.assertEqual(transcript["version"], "v0.4-poc")
        from uuid import UUID
        UUID(transcript["session_id"])
        self.assertEqual(transcript["bc_sync"]["status"], "synced")
        patches = [call for call in FakeBusinessCentral.calls if call["method"] == "PATCH"]
        uploads = [call for call in FakeBusinessCentral.calls if call["method"] == "STREAM"]
        self.assertEqual([call["payload"]["syncStatus"] for call in patches],
                         ["In Progress", "Completed"])
        self.assertTrue(all(call["if_match"] == 'W/"entity-1"' for call in patches))
        self.assertEqual([call["stream"] for call in uploads], ["transcriptStream", "summaryStream"])
        self.assertEqual(transcript["bc_application_no"], FakeBusinessCentral.application_no)
        sent_transcript = json.loads(uploads[0]["content"].decode("utf-8"))
        self.assertEqual(sent_transcript["bc_application_no"], FakeBusinessCentral.application_no)
        self.assertEqual(sent_transcript["session_id"], transcript["session_id"])
        self.assertEqual(sent_transcript["turns"], transcript["turns"])
        self.assertEqual(sent_transcript["candidate"], {"resume_file": transcript["candidate"]["resume_file"]})
        self.assertNotIn("bc_sync", sent_transcript)
        self.assertEqual(uploads[1]["content"].decode("utf-8").replace("\r\n", "\n"), summary)
        self.assertEqual([call["if_match"] for call in uploads], ['"transcriptStream-1"', '"summaryStream-1"'])
        self.assertTrue(all(call["content_type"] == "application/octet-stream" for call in uploads))
        self.assertTrue(all(call["http_method"] == "PATCH" for call in uploads))
        self.assertFalse(any(call["method"] == "PUT" for call in FakeBusinessCentral.calls))
        last_upload = max(FakeBusinessCentral.calls.index(call) for call in uploads)
        self.assertLess(last_upload, FakeBusinessCentral.calls.index(patches[-1]))
        resume_text = transcript["candidate"]["resume_text"]
        self.assertTrue(resume_text)
        self.assertFalse(any(resume_text in (json.dumps(call.get("payload", {}))
                                             + call.get("content", b"").decode("utf-8"))
                             for call in FakeBusinessCentral.calls))

    def test_bc_relative_entity_and_stream_links_resolve_from_service_root(self):
        from bc_client import BCClient

        FakeBusinessCentral.mode = "relative_links"
        client = BCClient.from_env(self.bc_environment())
        record = client.get_application(FakeBusinessCentral.application_no)
        collection_path = urlsplit(FakeBusinessCentral.calls[0]["path"]).path
        expected_record_path = collection_path + "('APP-TEST-001')"
        self.assertEqual(urlsplit(record.entity_url).path, expected_record_path)

        client.put_summary(record, b"synthetic summary")
        client.patch_metadata(record, "Completed", "technical", "00000000-0000-0000-0000-000000000002")
        writes = [call for call in FakeBusinessCentral.calls if call["method"] in {"STREAM", "PATCH"}]
        self.assertEqual([call["path"] for call in writes], [
            expected_record_path + "/summaryStream",
            expected_record_path,
        ])

    def test_bc_absolute_normalized_entity_and_stream_links_are_accepted(self):
        from bc_client import BCClient

        FakeBusinessCentral.mode = "absolute_normalized_links"
        client = BCClient.from_env(self.bc_environment())
        record = client.get_application(FakeBusinessCentral.application_no)
        self.assertEqual(urlsplit(record.entity_url).scheme, "http")
        self.assertIn("syntheticScreenings%28'APP-TEST-001'%29", record.entity_url)

        client.put_summary(record, b"synthetic summary")
        client.patch_metadata(record, "Completed", "technical", "00000000-0000-0000-0000-000000000002")
        writes = [call for call in FakeBusinessCentral.calls if call["method"] in {"STREAM", "PATCH"}]
        self.assertEqual([call["method"] for call in writes], ["STREAM", "PATCH"])
        self.assertIn("syntheticScreenings%28'APP-TEST-001'%29", writes[0]["path"])

    def test_bc_edit_links_reject_credentials_query_and_fragment(self):
        from bc_client import BCClient, BCError

        client = BCClient.from_env(self.bc_environment())
        for unsafe_mode in ("credential_edit_link", "query_edit_link", "fragment_edit_link"):
            with self.subTest(link=unsafe_mode):
                FakeBusinessCentral.mode = unsafe_mode
                with self.assertRaises(BCError):
                    client.get_application(FakeBusinessCentral.application_no)

        for unsafe_mode in ("credential_media_link", "query_media_link", "fragment_media_link"):
            with self.subTest(link=unsafe_mode):
                FakeBusinessCentral.mode = unsafe_mode
                record = client.get_application(FakeBusinessCentral.application_no)
                with self.assertRaises(BCError):
                    client.put_summary(record, b"synthetic summary")
        self.assertFalse(any(call["method"] == "STREAM" for call in FakeBusinessCentral.calls))

    def test_bc_edit_links_reject_cross_host_and_path_traversal(self):
        from bc_client import BCClient, BCError

        client = BCClient.from_env(self.bc_environment())
        for unsafe_mode in ("cross_host_edit_link", "traversal_edit_link"):
            with self.subTest(link=unsafe_mode):
                FakeBusinessCentral.mode = unsafe_mode
                with self.assertRaises(BCError):
                    client.get_application(FakeBusinessCentral.application_no)

        for unsafe_mode in ("cross_host_media_link", "traversal_media_link"):
            with self.subTest(link=unsafe_mode):
                FakeBusinessCentral.mode = unsafe_mode
                record = client.get_application(FakeBusinessCentral.application_no)
                with self.assertRaises(BCError):
                    client.put_summary(record, b"synthetic summary")
        self.assertFalse(any(call["method"] == "STREAM" for call in FakeBusinessCentral.calls))

    def test_bc_model_error_is_recorded_as_error_and_local_fallback_remains(self):
        FakeModel.mode = "unauthorized"
        code, output, transcript, summary = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, **self.bc_environment())
        self.assertEqual(code, 1, output)
        self.assertEqual(transcript["status"], "model_error")
        self.assertIn("Review transcript.json manually", summary)
        self.assertEqual(transcript["bc_sync"]["status"], "synced")
        patches = [call for call in FakeBusinessCentral.calls if call["method"] == "PATCH"]
        self.assertEqual(patches[-1]["payload"]["syncStatus"], "Error")

    def test_bc_review_error_maps_completed_interview_to_error(self):
        FakeModel.mode = "review_unauthorized"
        code, output, transcript, summary = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, **self.bc_environment())
        self.assertEqual(code, 1, output)
        self.assertEqual(transcript["status"], "completed")
        self.assertIn("Review transcript.json manually", summary)
        self.assertEqual(transcript["bc_sync"]["status"], "synced")
        patches = [call for call in FakeBusinessCentral.calls if call["method"] == "PATCH"]
        self.assertEqual(patches[-1]["payload"]["syncStatus"], "Error")

    def test_bc_eof_maps_to_skipped_and_preserves_fallback(self):
        code, output, transcript, summary = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, answers="", **self.bc_environment())
        self.assertEqual(code, 0, output)
        self.assertEqual(transcript["status"], "interrupted")
        self.assertIn("Review transcript.json manually", summary)
        self.assertEqual(transcript["bc_sync"]["status"], "synced")
        patches = [call for call in FakeBusinessCentral.calls if call["method"] == "PATCH"]
        self.assertEqual(patches[-1]["payload"]["syncStatus"], "Skipped")

    def test_bc_keyboard_interrupt_maps_to_skipped_and_preserves_fallback(self):
        import screening_poc

        environment = {
            **self.bc_environment(),
            "POC_API_BASE": self.base,
            "POC_MODEL": "test-model",
            "POC_API_KEY": "test-key-123",
        }
        with patch.dict(os.environ, environment, clear=False):
            settings = screening_poc.model_settings("test-model")
            with patch.object(screening_poc, "ROOT", self.tmp):
                with patch("builtins.input", side_effect=KeyboardInterrupt):
                    code = screening_poc.run_interview(
                        "Junior Analyst", RESUME, RESUME.read_text(encoding="utf-8"),
                        settings, 3, 1, "technical", FakeBusinessCentral.application_no,
                    )

        transcripts = list((self.tmp / "poc_outputs").glob("*/transcript.json"))
        self.assertEqual(len(transcripts), 1)
        transcript = json.loads(transcripts[0].read_text(encoding="utf-8"))
        summary = transcripts[0].with_name("summary.md").read_text(encoding="utf-8")
        self.assertEqual(code, 0)
        self.assertEqual(transcript["status"], "interrupted")
        self.assertIn("Review transcript.json manually", summary)
        self.assertEqual(transcript["bc_sync"]["status"], "synced")
        patches = [call for call in FakeBusinessCentral.calls if call["method"] == "PATCH"]
        uploads = [call for call in FakeBusinessCentral.calls if call["method"] == "STREAM"]
        self.assertEqual(patches[-1]["payload"]["syncStatus"], "Skipped")
        self.assertEqual([call["stream"] for call in uploads], ["transcriptStream", "summaryStream"])
        self.assertEqual(json.loads(uploads[0]["content"])["status"], "interrupted")
        self.assertEqual(uploads[1]["content"].decode("utf-8").replace("\r\n", "\n"), summary)

    def test_bc_user_done_maps_to_completed(self):
        code, output, transcript, summary = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no,
            answers="First synthetic answer.\ndone\n", **self.bc_environment())
        self.assertEqual(code, 0, output)
        self.assertEqual(transcript["status"], "user_finished")
        self.assertIn("## Quick takeaway", summary)
        patches = [call for call in FakeBusinessCentral.calls if call["method"] == "PATCH"]
        self.assertEqual(patches[-1]["payload"]["syncStatus"], "Completed")

    def test_bc_stream_link_failure_fails_closed_and_keeps_local_files(self):
        FakeBusinessCentral.mode = "no_media_link"
        code, output, transcript, summary = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, **self.bc_environment())
        self.assertEqual(code, 1, output)
        self.assertIn("Saved transcript:", output)
        self.assertIn("Quick takeaway", summary)
        self.assertEqual(transcript["bc_sync"]["status"], "error")
        patches = [call for call in FakeBusinessCentral.calls if call["method"] == "PATCH"]
        self.assertEqual(patches[-1]["payload"]["syncStatus"], "Error")
        self.assertFalse(any(call["method"] == "STREAM" for call in FakeBusinessCentral.calls))

    def test_bc_missing_stream_edit_link_fails_closed_without_put(self):
        from bc_client import BCClient, BCError

        FakeBusinessCentral.mode = "no_media_link"
        client = BCClient.from_env(self.bc_environment())
        record = client.get_application(FakeBusinessCentral.application_no)
        with self.assertRaises(BCError) as raised:
            client.put_summary(record, b"synthetic summary")
        self.assertIn("did not expose a summary stream edit link", str(raised.exception))
        self.assertFalse(any(call["method"] == "STREAM" for call in FakeBusinessCentral.calls))

    def test_bc_missing_stream_etag_uses_record_etag(self):
        # Real BC API pages publish media edit links for BLOB streams but no media ETag.
        from bc_client import BCClient

        FakeBusinessCentral.mode = "no_media_etag"
        client = BCClient.from_env(self.bc_environment())
        record = client.get_application(FakeBusinessCentral.application_no)
        client.put_transcript(record, b"{}")
        uploads = [call for call in FakeBusinessCentral.calls if call["method"] == "STREAM"]
        self.assertEqual(len(uploads), 1)
        self.assertEqual(uploads[0]["if_match"], 'W/"entity-1"')
        self.assertEqual(uploads[0]["http_method"], "PATCH")

    def test_bc_missing_configuration_warns_before_interview(self):
        environment = self.bc_environment()
        environment["BC_FIELD_TRANSCRIPT"] = ""
        code, output, transcript, summary = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, **environment)
        self.assertEqual(code, 1, output)
        warning = output.find("Warning: Set the required Business Central environment variables: BC_FIELD_TRANSCRIPT.")
        self.assertGreaterEqual(warning, 0, output)
        self.assertEqual(transcript["bc_sync"]["status"], "error")
        self.assertFalse(any(call["method"] in {"STREAM", "PATCH"} for call in FakeBusinessCentral.calls))

    def test_bc_transcript_stream_fails_closed_without_media_link(self):
        from bc_client import BCClient, BCError

        FakeBusinessCentral.mode = "no_media_link"
        client = BCClient.from_env(self.bc_environment())
        record = client.get_application(FakeBusinessCentral.application_no)
        with self.assertRaises(BCError) as raised:
            client.put_transcript(record, b"{}")
        self.assertIn("did not expose a transcript stream edit link", str(raised.exception))
        self.assertFalse(any(call["method"] == "STREAM" for call in FakeBusinessCentral.calls))

    def test_bc_client_redacts_server_errors_and_blocks_redirects(self):
        from bc_client import BCClient, BCError

        client = BCClient.from_env(self.bc_environment())
        FakeBusinessCentral.mode = "unauthorized"
        with self.assertRaises(BCError) as unauthorized:
            client.get_application(FakeBusinessCentral.application_no)
        self.assertIn("HTTP 401", str(unauthorized.exception))
        self.assertNotIn("synthetic provider detail", str(unauthorized.exception))
        self.assertNotIn("synthetic-only", str(unauthorized.exception))

        FakeBusinessCentral.mode = "redirect"
        with self.assertRaises(BCError) as redirected:
            client.get_application(FakeBusinessCentral.application_no)
        self.assertIn("redirected", str(redirected.exception))
        self.assertNotIn("synthetic-only", str(redirected.exception))

    def test_bc_api_failure_preserves_local_outputs_and_suppresses_body(self):
        FakeBusinessCentral.mode = "unauthorized"
        code, output, transcript, summary = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, **self.bc_environment())
        self.assertEqual(code, 1, output)
        self.assertIn("Saved transcript:", output)
        self.assertIn("Quick takeaway", summary)
        self.assertEqual(transcript["bc_sync"]["status"], "error")
        self.assertNotIn("synthetic provider detail", output)
        self.assertNotIn("synthetic-only", output)

    def test_responses_wire_and_custom_header_cover_planned_topics(self):
        code, output, t, summary = self.run_poc(
            POC_WIRE_API="responses", POC_API_KEY_HEADER="Ocp-Apim-Subscription-Key")
        self.assertEqual(code, 0, output)
        self.assertEqual((t["schema"], t["status"], t["mode"]), ("screening-session/0.3", "completed", "technical"))
        self.assertEqual(t["version"], "v0.3-poc")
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
