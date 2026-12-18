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
    """OpenAI-compatible stand-in. `mode`: normal | next_topic | always_marker | opening_marker_retry |
    marker_text | bad_plan | redirect | unauthorized | review_unauthorized."""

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
        elif self.mode == "always_marker":
            text = "[[NEXT_TOPIC]]"  # Even for openings and the opening retry.
        elif self.mode == "opening_marker_retry" and "opening question is required" not in last:
            text = "[[NEXT_TOPIC]]" if "opening question" in last else "Tell me about a concrete example?"
        elif self.mode == "opening_marker_retry":
            text = "What did you change, and why?"  # Answer to the one opening retry.
        elif self.mode == "marker_text" and "opening question" in last:
            text = "[[NEXT_TOPIC]] Tell me about a concrete example?"
        elif self.mode == "marker_text":
            text = "That answer already covers the topic. [[NEXT_TOPIC]]"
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
    other_session = "00000000-0000-0000-0000-0000000000aa"
    # Record state: a metadata PATCH updates it, as real BC does, so the rerun guard sees earlier writes.
    remote_status = "Not Started"
    remote_session = "00000000-0000-0000-0000-000000000000"
    remote_sync_note = ""
    remote_synced_at = "0001-01-01T00:00:00Z"  # How BC serialises an empty DateTime.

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
        if self.mode in {"relative_links", "sandbox_shape"}:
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
        # Mirrors the masked sandbox lookup of 2026-12-17 with synthetic names (the real ones stay in local
        # notes): six string properties; type annotations for the enum, GUID and DateTimeOffset; relative
        # editLink/id; absolute stream edit/read links; no stream media ETag; no ETag header.
        entity = {
            "@odata.etag": 'W/"entity-1"',
            "@odata.editLink": edit_link,
            "@odata.id": edit_link,
            "@odata.type": "#Microsoft.NAV.syntheticScreening",
            "applicationKey": self.application_no,
            "syncStatus@odata.type": "#Microsoft.NAV.syntheticScreeningStatus",
            "syncStatus": FakeBusinessCentral.remote_status,
            "screeningMode": "",
            "screeningSessionGuid@odata.type": "#Guid",
            "screeningSessionGuid": FakeBusinessCentral.remote_session,
            "syncNote": FakeBusinessCentral.remote_sync_note,
            "lastSyncedAt@odata.type": "#DateTimeOffset",
            "lastSyncedAt": FakeBusinessCentral.remote_synced_at,
        }
        for stream in ("summaryStream", "transcriptStream"):
            if self.mode not in {"no_media_etag", "sandbox_shape"}:
                entity[stream + "@odata.mediaEtag"] = f'"{stream}-1"'
            if self.mode != "no_media_link":
                entity[stream + "@odata.mediaEditLink"] = self.media_link(record_url, stream)
                entity[stream + "@odata.mediaReadLink"] = self.media_link(record_url, stream)
        body = json.dumps({"value": [entity]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        if self.mode != "sandbox_shape":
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
        if self.mode == "sandbox_shape":
            return f"http://127.0.0.1:{self.server.server_port}{record_url}/{stream}"  # Absolute, no /$value.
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
            if self.mode == "summary_conflict" and stream == "summaryStream":
                self.send_response(412)  # The record changed between the lookup and this upload.
                self.end_headers()
                self.wfile.write(b"synthetic provider detail")
                return
            self.send_response(204)
            self.end_headers()
            return
        payload = json.loads(body)
        FakeBusinessCentral.calls.append({
            "method": "PATCH", "path": self.path, "if_match": self.headers.get("If-Match"),
            "payload": payload,
        })
        if "lastSyncedAt" in payload:  # Read-only on the API page; BC rejects writes to it.
            self.send_response(400)
            self.end_headers()
            return
        if payload.get("syncStatus", FakeBusinessCentral.remote_status) != FakeBusinessCentral.remote_status:
            FakeBusinessCentral.remote_synced_at = "2026-12-17T10:00:00Z"  # The page sets it on status change.
        FakeBusinessCentral.remote_sync_note = payload.get("syncNote", FakeBusinessCentral.remote_sync_note)
        FakeBusinessCentral.remote_status = payload.get("syncStatus", FakeBusinessCentral.remote_status)
        FakeBusinessCentral.remote_session = payload.get("screeningSessionGuid", FakeBusinessCentral.remote_session)
        if self.mode == "completed_after_setup" and payload.get("syncStatus") == "In Progress":
            # Another session finishes the same application while this interview is running.
            FakeBusinessCentral.remote_status = "Completed"
            FakeBusinessCentral.remote_session = self.other_session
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
        FakeBusinessCentral.remote_status = "Not Started"
        FakeBusinessCentral.remote_session = "00000000-0000-0000-0000-000000000000"
        FakeBusinessCentral.remote_sync_note = ""
        FakeBusinessCentral.remote_synced_at = "0001-01-01T00:00:00Z"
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

    def run_in_process(self, input_effect, environment=None):
        """Run one BC opt-in interview in this process, so tests can patch input() and the BC client.

        Returns (exit code or raised exception, transcript, summary)."""
        import screening_poc

        environment = {
            **(environment or self.bc_environment()),
            "POC_API_BASE": self.base,
            "POC_MODEL": "test-model",
            "POC_API_KEY": "test-key-123",
        }
        result = None
        with patch.dict(os.environ, environment, clear=False):
            for name in [k for k in os.environ if k.startswith(("POC_", "BC_")) and k not in environment]:
                del os.environ[name]  # Ignore the owner's real settings; patch.dict restores them.
            settings = screening_poc.model_settings("test-model")
            with patch.object(screening_poc, "ROOT", self.tmp):
                with patch("builtins.input", side_effect=input_effect):
                    try:
                        result = screening_poc.run_interview(
                            "Junior Analyst", RESUME, RESUME.read_text(encoding="utf-8"),
                            settings, 3, 1, "technical", FakeBusinessCentral.application_no,
                        )
                    except Exception as exc:  # The test inspects re-raised file errors.
                        result = exc
        transcripts = list((self.tmp / "poc_outputs").glob("*/transcript.json"))
        self.assertEqual(len(transcripts), 1)
        transcript = json.loads(transcripts[0].read_text(encoding="utf-8"))
        summary = transcripts[0].with_name("summary.md").read_text(encoding="utf-8")
        return result, transcript, summary

    def run_resync(self, *args, **env):
        """Run --bc-resync in a subprocess with BC settings only: no POC_* model configuration at all."""
        environ = {k: v for k, v in os.environ.items() if not k.startswith(("POC_", "BC_"))}
        environ.update(PYTHONIOENCODING="utf-8", **env)
        done = subprocess.run([sys.executable, str(self.tmp / "screening_poc.py"), *args],
                              capture_output=True, text=True, encoding="utf-8", env=environ, timeout=60)
        return done.returncode, done.stdout + done.stderr

    def latest_run_folder(self):
        return sorted((self.tmp / "poc_outputs").iterdir())[-1]

    def failed_bc_run(self):
        """One interview whose summary upload is rejected (412), leaving a saved run to resync."""
        FakeBusinessCentral.mode = "summary_conflict"
        code, output, transcript, _ = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, **self.bc_environment())
        self.assertEqual((code, transcript["bc_sync"]["status"]), (1, "error"), output)
        FakeBusinessCentral.mode = "normal"
        FakeBusinessCentral.calls.clear()
        FakeModel.calls.clear()
        return self.latest_run_folder(), transcript

    def bc_calls(self, method):
        return [call for call in FakeBusinessCentral.calls if call["method"] == method]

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
        sync = transcript["bc_sync"]
        self.assertEqual((sync["status"], sync["remote_status"], sync["transcript"]),
                         ("synced", "Completed", "uploaded"))
        self.assertIn("synced_at_utc", sync)
        self.assertNotIn("Notice: BC_FIELD_TRANSCRIPT", output)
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
        code, transcript, summary = self.run_in_process(KeyboardInterrupt)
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

    def test_bc_ctrl_c_during_sync_marks_error_and_records_it(self):
        from bc_client import BCClient

        with patch.object(BCClient, "put_summary", side_effect=KeyboardInterrupt):
            code, transcript, summary = self.run_in_process(lambda prompt: "My synthetic answer.")
        self.assertEqual(code, 1)
        self.assertEqual(transcript["status"], "completed")
        self.assertIn("## Quick takeaway", summary)
        self.assertEqual(transcript["bc_sync"], {
            "status": "error", "message": "Business Central sync was interrupted.",
            "attempted_status": "Completed", "transcript": "uploaded", "error_status_written": True,
            "source": "interview",
        })
        self.assertEqual([call["payload"]["syncStatus"] for call in self.bc_calls("PATCH")],
                         ["In Progress", "Error"])
        self.assertEqual([call["stream"] for call in self.bc_calls("STREAM")], ["transcriptStream"])

    def test_bc_second_ctrl_c_skips_error_status_and_says_so(self):
        from bc_client import BCClient

        original_patch = BCClient.patch_metadata

        def interrupt_error_status(client, record, status, mode, session_id, sync_message=None):
            if status == "Error":
                raise KeyboardInterrupt
            return original_patch(client, record, status, mode, session_id, sync_message)

        with patch.object(BCClient, "put_summary", side_effect=KeyboardInterrupt):
            with patch.object(BCClient, "patch_metadata", new=interrupt_error_status):
                code, transcript, summary = self.run_in_process(lambda prompt: "My synthetic answer.")
        self.assertEqual(code, 1)
        self.assertEqual(transcript["bc_sync"]["status"], "error")
        self.assertIs(transcript["bc_sync"]["error_status_written"], False)
        self.assertEqual([call["payload"]["syncStatus"] for call in self.bc_calls("PATCH")], ["In Progress"])

    def test_bc_summary_conflict_after_transcript_marks_error(self):
        FakeBusinessCentral.mode = "summary_conflict"
        code, output, transcript, summary = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, **self.bc_environment())
        self.assertEqual(code, 1, output)
        self.assertIn("HTTP 412", output)
        self.assertNotIn("synthetic provider detail", output)
        self.assertIn("## Quick takeaway", summary)
        sync = transcript["bc_sync"]
        self.assertEqual((sync["status"], sync["attempted_status"], sync["transcript"], sync["error_status_written"]),
                         ("error", "Completed", "uploaded", True))
        self.assertIn("HTTP 412", sync["message"])
        self.assertEqual([call["stream"] for call in self.bc_calls("STREAM")], ["transcriptStream", "summaryStream"])
        self.assertEqual([call["payload"]["syncStatus"] for call in self.bc_calls("PATCH")],
                         ["In Progress", "Error"])

    def test_bc_file_error_closes_out_record_then_reraises(self):
        code, transcript, summary = self.run_in_process(OSError("synthetic disk error"))
        self.assertIsInstance(code, OSError)
        self.assertEqual(transcript["status"], "file_error")
        self.assertIn("Review transcript.json manually", summary)
        self.assertEqual(transcript["bc_sync"]["status"], "synced")
        self.assertEqual(transcript["bc_sync"]["remote_status"], "Error")
        self.assertEqual([call["payload"]["syncStatus"] for call in self.bc_calls("PATCH")],
                         ["In Progress", "Error"])
        self.assertFalse(any("Write a scannable review" in json.dumps(call["body"]) for call in FakeModel.calls))

    def test_bc_ctrl_c_during_setup_skips_interview_and_marks_skipped(self):
        from bc_client import BCClient

        original_get = BCClient.get_application
        lookups = []

        def interrupt_first_lookup(client, application_no):
            lookups.append(application_no)
            if len(lookups) == 1:
                raise KeyboardInterrupt
            return original_get(client, application_no)

        with patch.object(BCClient, "get_application", new=interrupt_first_lookup):
            code, transcript, summary = self.run_in_process(lambda prompt: "unused")
        self.assertEqual(code, 0)
        self.assertEqual(transcript["status"], "interrupted")
        self.assertEqual(transcript["turns"], [])
        self.assertEqual(FakeModel.calls, [])
        self.assertEqual(transcript["bc_sync"]["status"], "synced")
        self.assertEqual([call["payload"]["syncStatus"] for call in self.bc_calls("PATCH")], ["Skipped"])

    def test_bc_transcript_field_is_optional_and_keeps_transcript_local(self):
        environment = self.bc_environment()
        del environment["BC_FIELD_TRANSCRIPT"]
        code, output, transcript, summary = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, **environment)
        self.assertEqual(code, 0, output)
        notice = output.find("Notice: BC_FIELD_TRANSCRIPT is not set")
        self.assertGreaterEqual(notice, 0, output)
        self.assertEqual(transcript["bc_sync"]["status"], "synced")
        self.assertEqual(transcript["bc_sync"]["transcript"], "local_only")
        self.assertEqual([call["stream"] for call in self.bc_calls("STREAM")], ["summaryStream"])
        self.assertEqual([call["payload"]["syncStatus"] for call in self.bc_calls("PATCH")],
                         ["In Progress", "Completed"])

    def test_bc_config_transcript_mapping_is_optional_but_validated(self):
        from bc_client import BCClient, BCError

        environment = self.bc_environment()
        del environment["BC_FIELD_TRANSCRIPT"]
        client = BCClient.from_env(environment)
        self.assertFalse(client.transcript_enabled)
        self.assertNotIn("transcript", client.config.fields)
        record = client.get_application(FakeBusinessCentral.application_no)
        with self.assertRaises(BCError) as raised:
            client.put_transcript(record, b"{}")
        self.assertIn("BC_FIELD_TRANSCRIPT is unset", str(raised.exception))
        self.assertEqual(self.bc_calls("STREAM"), [])

        self.assertTrue(BCClient.from_env(self.bc_environment()).transcript_enabled)
        with self.assertRaises(BCError):
            BCClient.from_env({**self.bc_environment(), "BC_FIELD_TRANSCRIPT": "<transcript property>"})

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
        environment["BC_FIELD_SUMMARY"] = ""
        code, output, transcript, summary = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, **environment)
        self.assertEqual(code, 1, output)
        warning = output.find("Warning: Set the required Business Central environment variables: BC_FIELD_SUMMARY.")
        self.assertGreaterEqual(warning, 0, output)
        self.assertEqual(transcript["bc_sync"]["status"], "error")
        self.assertIs(transcript["bc_sync"]["error_status_written"], False)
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

    def model_call_kinds(self):
        kinds = []
        for call in FakeModel.calls:
            messages = call["body"].get("input") or call["body"].get("messages")
            system = messages[0]["content"]
            kinds.append("plan" if system.startswith("Plan") else
                         "review" if system.startswith("Write a scannable review") else "question")
        return kinds

    def opening_retries(self):
        import screening_poc
        return [call for call in FakeModel.calls
                if (call["body"].get("input") or call["body"].get("messages"))[-1]["content"]
                == screening_poc.OPENING_REQUIRED]

    # --- S2: zero-answer exit, NEXT_TOPIC handling, answer cap, topic progress ---

    def test_s2_done_or_exit_with_zero_answers_skips_review(self):
        for word in ("done", "exit"):
            with self.subTest(word=word):
                FakeModel.calls.clear()
                code, output, t, summary = self.run_poc(answers=f"{word}\n")
                self.assertEqual((code, t["status"]), (0, "user_finished"), output)
                self.assertEqual(len(t["turns"]), 1)
                self.assertIsNone(t["turns"][0]["answer"])
                self.assertEqual(self.model_call_kinds(), ["plan", "question"])
                self.assertIn("No answers were recorded, so no review summary is generated.", output)
                self.assertNotIn("Generating the review summary", output)
                self.assertIn("No answers were recorded, so no model review was generated.", summary)
                self.assertNotIn("## Quick takeaway", summary)

    def test_s2_bc_done_with_zero_answers_maps_to_skipped(self):
        code, output, transcript, summary = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, answers="done\n", **self.bc_environment())
        self.assertEqual(code, 0, output)
        self.assertEqual(transcript["status"], "user_finished")
        self.assertEqual((transcript["bc_sync"]["status"], transcript["bc_sync"]["remote_status"]),
                         ("synced", "Skipped"))
        self.assertEqual([call["payload"]["syncStatus"] for call in self.bc_calls("PATCH")],
                         ["In Progress", "Skipped"])
        self.assertEqual([call["stream"] for call in self.bc_calls("STREAM")], ["transcriptStream", "summaryStream"])
        self.assertNotIn("review", self.model_call_kinds())

    def test_s2_one_answer_then_done_still_reviews_and_completes(self):
        code, output, transcript, summary = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no,
            answers="One synthetic answer.\nexit\n", **self.bc_environment())
        self.assertEqual(code, 0, output)
        self.assertEqual(self.model_call_kinds()[-1], "review")
        self.assertEqual(transcript["bc_sync"]["remote_status"], "Completed")

    def test_s2_remote_status_mapping(self):
        import screening_poc

        summary = self.tmp / "summary.md"
        summary.write_text("synthetic", encoding="utf-8")
        answered = [{"answer": "yes"}]
        unanswered = [{"answer": None}]
        cases = [
            ("completed", answered, False, "Completed"),
            ("user_finished", answered, False, "Completed"),
            ("user_finished", unanswered, False, "Skipped"),
            ("user_finished", [], False, "Skipped"),
            ("interrupted", answered, False, "Skipped"),
            ("completed", answered, True, "Error"),
            ("model_error", answered, False, "Error"),
            ("file_error", unanswered, False, "Error"),
            ("unexpected_error", answered, False, "Error"),
        ]
        for status, turns, summary_error, expected in cases:
            with self.subTest(status=status, turns=turns, summary_error=summary_error):
                session = {"status": status, "turns": turns}
                self.assertEqual(screening_poc.bc_remote_status(session, summary_error, summary), expected)
        self.assertEqual(screening_poc.bc_remote_status(
            {"status": "completed", "turns": answered}, False, self.tmp / "missing.md"), "Error")

    def test_s2_next_topic_on_opening_is_ignored_and_retried_once(self):
        FakeModel.mode = "opening_marker_retry"
        code, output, t, _ = self.run_poc()
        self.assertEqual((code, t["status"]), (0, "completed"), output)
        self.assertEqual([x["kind"] for x in t["turns"]], ["opening", "follow_up"] * 3)
        self.assertEqual([x["question"] for x in t["turns"] if x["kind"] == "opening"],
                         ["What did you change, and why?"] * 3)
        self.assertEqual(len(self.opening_retries()), 3)

    def test_s2_marker_only_opening_falls_back_to_generic_question(self):
        FakeModel.mode = "always_marker"
        code, output, t, summary = self.run_poc()
        self.assertEqual((code, t["status"]), (0, "completed"), output)
        self.assertEqual([x["kind"] for x in t["turns"]], ["opening"] * 3)
        self.assertEqual(t["turns"][0]["question"],
                         'Please describe one concrete example from your experience that relates to "Data cleaning".')
        self.assertFalse(any("[[NEXT_TOPIC]]" in x["question"] for x in t["turns"]))
        self.assertEqual(len(self.opening_retries()), 3)  # Exactly one retry per topic.
        self.assertEqual(self.model_call_kinds().count("question"), 9)  # opening + retry + follow-up, x3
        self.assertIn("## Quick takeaway", summary)

    def test_s2_next_topic_mid_text_strips_opening_and_skips_follow_up(self):
        FakeModel.mode = "marker_text"
        code, output, t, _ = self.run_poc("--follow-ups", "2")
        self.assertEqual((code, t["status"]), (0, "completed"), output)
        self.assertEqual([x["kind"] for x in t["turns"]], ["opening"] * 3)
        self.assertEqual([x["question"] for x in t["turns"]], ["Tell me about a concrete example?"] * 3)
        self.assertEqual(self.opening_retries(), [])
        self.assertNotIn("covers the topic", output)

    def test_s2_long_answer_is_capped_with_notice(self):
        import screening_poc

        long_answer = "x" * (screening_poc.MAX_ANSWER_CHARS + 500)
        code, output, t, _ = self.run_poc(answers=long_answer + "\n" + ANSWERS)
        self.assertEqual((code, t["status"]), (0, "completed"), output)
        self.assertEqual(len(t["turns"][0]["answer"]), 4000)
        self.assertEqual(t["turns"][0]["answer_truncated_from"], 4500)
        self.assertIn("Note: your answer was 4,500 characters; only the first 4,000 are kept.", output)
        self.assertTrue(all("answer_truncated_from" not in turn for turn in t["turns"][1:]))
        self.assertFalse(any("x" * 4001 in json.dumps(call["body"]) for call in FakeModel.calls))

    def test_s2_answer_at_the_limit_is_kept_whole(self):
        code, output, t, _ = self.run_poc(answers="y" * 4000 + "\n" + ANSWERS)
        self.assertEqual(len(t["turns"][0]["answer"]), 4000)
        self.assertNotIn("answer_truncated_from", t["turns"][0])
        self.assertNotIn("only the first", output)

    def test_s2_progress_shows_topic_x_of_y(self):
        code, output, t, _ = self.run_poc()
        self.assertEqual(code, 0, output)
        self.assertIn("Q1 (Topic 1 of 3: Data cleaning, opening): ", output)
        self.assertIn("Q4 (Topic 2 of 3: Team communication, follow-up): ", output)
        self.assertIn("Q6 (Topic 3 of 3: Testing, follow-up): ", output)

    def test_s2_readme_documents_behaviors(self):
        readme = (HERE / "README.md").read_text(encoding="utf-8")
        for phrase in ("Topic X of Y", "4,000 characters", "answer_truncated_from",
                       "no answers", "no review", "opening question", "`Skipped`"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, readme)

    # --- S3: rerun guard (--bc-overwrite) and --bc-resync ---

    def test_s3_guard_unit_matches_only_the_same_session(self):
        from bc_client import BCClient, BCRecord

        client = BCClient.from_env(self.bc_environment())
        mine = "00000000-0000-0000-0000-0000000000bb"

        def record(status, session):
            return BCRecord("unused", 'W/"1"', {"syncStatus": status, "screeningSessionGuid": session})

        cases = [
            (record("Completed", FakeBusinessCentral.other_session), True),
            (record("Completed", "00000000-0000-0000-0000-000000000000"), True),
            (record("Completed", ""), True),
            (record("Completed", mine), False),
            (record("Completed", "{" + mine.upper() + "}"), False),
            (record("In Progress", FakeBusinessCentral.other_session), False),
            (record("Error", FakeBusinessCentral.other_session), False),
            (record("Skipped", FakeBusinessCentral.other_session), False),
        ]
        for rec, blocked in cases:
            with self.subTest(entity=rec.entity):
                self.assertIs(client.completed_by_other_session(rec, mine), blocked)

    def test_s3_rerun_blocked_when_another_session_completed(self):
        FakeBusinessCentral.remote_status = "Completed"
        FakeBusinessCentral.remote_session = FakeBusinessCentral.other_session
        code, output, transcript, summary = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, **self.bc_environment())
        self.assertEqual(code, 1, output)
        self.assertIn("already shows Completed for another screening session", output)
        self.assertIn("--bc-overwrite", output)
        self.assertEqual(transcript["status"], "blocked")
        self.assertEqual(transcript["bc_sync"]["status"], "blocked")
        self.assertEqual(transcript["turns"], [])
        self.assertIn("Session status: blocked", summary)
        self.assertEqual(FakeModel.calls, [])
        self.assertEqual(self.bc_calls("PATCH") + self.bc_calls("STREAM"), [])
        self.assertEqual((FakeBusinessCentral.remote_status, FakeBusinessCentral.remote_session),
                         ("Completed", FakeBusinessCentral.other_session))

    def test_s3_rerun_allowed_with_overwrite(self):
        FakeBusinessCentral.remote_status = "Completed"
        FakeBusinessCentral.remote_session = FakeBusinessCentral.other_session
        code, output, transcript, _ = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, "--bc-overwrite", **self.bc_environment())
        self.assertEqual(code, 0, output)
        self.assertIn("Notice: --bc-overwrite is set", output)
        sync = transcript["bc_sync"]
        self.assertEqual((sync["status"], sync["remote_status"], sync["overwrite"]), ("synced", "Completed", True))
        self.assertEqual([call["payload"]["syncStatus"] for call in self.bc_calls("PATCH")],
                         ["In Progress", "Completed"])
        self.assertEqual(FakeBusinessCentral.remote_session, transcript["session_id"])

    def test_s3_same_application_rerun_after_own_skipped_or_error_is_allowed(self):
        for earlier in ("Skipped", "Error", "In Progress"):
            with self.subTest(earlier=earlier):
                FakeBusinessCentral.calls.clear()
                FakeBusinessCentral.remote_status = earlier
                FakeBusinessCentral.remote_session = FakeBusinessCentral.other_session
                code, output, transcript, _ = self.run_poc(
                    "--bc-app-no", FakeBusinessCentral.application_no, **self.bc_environment())
                self.assertEqual((code, transcript["bc_sync"]["status"]), (0, "synced"), output)

    def test_s3_guard_at_final_sync_writes_nothing(self):
        FakeBusinessCentral.mode = "completed_after_setup"
        code, output, transcript, summary = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, **self.bc_environment())
        self.assertEqual(code, 1, output)
        self.assertEqual(transcript["status"], "completed")
        self.assertIn("## Quick takeaway", summary)
        self.assertEqual(transcript["bc_sync"]["status"], "blocked")
        self.assertEqual(transcript["bc_sync"]["attempted_status"], "Completed")
        self.assertEqual(self.bc_calls("STREAM"), [])
        self.assertEqual([call["payload"]["syncStatus"] for call in self.bc_calls("PATCH")], ["In Progress"])
        self.assertEqual(FakeBusinessCentral.remote_session, FakeBusinessCentral.other_session)

    def test_s3_resync_saved_run_with_zero_model_calls(self):
        folder, first = self.failed_bc_run()
        code, output = self.run_resync("--bc-resync", str(folder), **self.bc_environment())
        self.assertEqual(code, 0, output)
        self.assertIn("no model calls", output)
        self.assertEqual(FakeModel.calls, [])
        self.assertEqual([call["stream"] for call in self.bc_calls("STREAM")], ["transcriptStream", "summaryStream"])
        self.assertEqual([call["payload"]["syncStatus"] for call in self.bc_calls("PATCH")], ["Completed"])
        self.assertEqual(self.bc_calls("PATCH")[0]["payload"]["screeningSessionGuid"], first["session_id"])
        saved = json.loads((folder / "transcript.json").read_text(encoding="utf-8"))
        sync = saved["bc_sync"]
        self.assertEqual((sync["status"], sync["remote_status"], sync["source"], sync["transcript"]),
                         ("synced", "Completed", "resync", "uploaded"))
        self.assertEqual(saved["turns"], first["turns"])
        self.assertEqual(self.bc_calls("STREAM")[1]["content"], (folder / "summary.md").read_bytes())
        sent = json.loads(self.bc_calls("STREAM")[0]["content"])
        self.assertNotIn("resume_text", sent["candidate"])
        self.assertNotIn("bc_sync", sent)

    def test_s3_resync_keeps_recorded_status(self):
        FakeBusinessCentral.mode = "summary_conflict"
        code, output, first, _ = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, answers="", **self.bc_environment())
        self.assertEqual(first["bc_sync"]["attempted_status"], "Skipped", output)
        FakeBusinessCentral.mode = "normal"
        FakeBusinessCentral.calls.clear()
        code, output = self.run_resync("--bc-resync", str(self.latest_run_folder()), **self.bc_environment())
        self.assertEqual(code, 0, output)
        self.assertEqual([call["payload"]["syncStatus"] for call in self.bc_calls("PATCH")], ["Skipped"])

    def test_s3_resync_status_derivation(self):
        import screening_poc

        summary = self.tmp / "summary.md"
        summary.write_text("synthetic", encoding="utf-8")
        answered = [{"answer": "yes"}]
        cases = [
            ({"status": "completed", "turns": answered, "bc_sync": {"attempted_status": "Error"}}, "Error"),
            ({"status": "completed", "turns": answered, "bc_sync": {"remote_status": "Completed"}}, "Completed"),
            ({"status": "completed", "turns": answered, "bc_sync": {"status": "pending"}}, "Completed"),
            ({"status": "completed", "turns": answered, "review": "failed", "bc_sync": {}}, "Error"),
            ({"status": "interrupted", "turns": answered, "bc_sync": {"status": "pending"}}, "Skipped"),
            ({"status": "in_progress", "turns": answered, "bc_sync": {"status": "pending"}}, "Error"),
            ({"status": "user_finished", "turns": [{"answer": None}]}, "Skipped"),
        ]
        for session, expected in cases:
            with self.subTest(session=session):
                self.assertEqual(screening_poc.resync_status(session, summary), expected)

    def test_s3_resync_without_transcript_field_keeps_transcript_local(self):
        folder, _ = self.failed_bc_run()
        environment = self.bc_environment()
        del environment["BC_FIELD_TRANSCRIPT"]
        code, output = self.run_resync("--bc-resync", str(folder), **environment)
        self.assertEqual(code, 0, output)
        self.assertEqual([call["stream"] for call in self.bc_calls("STREAM")], ["summaryStream"])
        saved = json.loads((folder / "transcript.json").read_text(encoding="utf-8"))
        self.assertEqual((saved["bc_sync"]["status"], saved["bc_sync"]["transcript"]), ("synced", "local_only"))

    def test_s3_resync_blocked_by_other_session_unless_overwrite(self):
        folder, first = self.failed_bc_run()
        FakeBusinessCentral.remote_status = "Completed"
        FakeBusinessCentral.remote_session = FakeBusinessCentral.other_session
        code, output = self.run_resync("--bc-resync", str(folder), **self.bc_environment())
        self.assertEqual(code, 1, output)
        self.assertIn("--bc-overwrite", output)
        self.assertEqual(self.bc_calls("PATCH") + self.bc_calls("STREAM"), [])
        saved = json.loads((folder / "transcript.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["bc_sync"]["status"], "blocked")

        code, output = self.run_resync("--bc-resync", str(folder), "--bc-overwrite", **self.bc_environment())
        self.assertEqual(code, 0, output)
        self.assertEqual(FakeBusinessCentral.remote_session, first["session_id"])
        self.assertEqual(FakeModel.calls, [])

    def test_s3_resync_fails_cleanly_on_bad_run_folders(self):
        base = self.tmp / "bad_runs"
        base.mkdir()
        good_folder, _ = self.failed_bc_run()
        good = json.loads((good_folder / "transcript.json").read_text(encoding="utf-8"))

        def make(name, transcript=None, raw=None, summary=True):
            folder = base / name
            folder.mkdir()
            if raw is not None:
                (folder / "transcript.json").write_text(raw, encoding="utf-8")
            elif transcript is not None:
                (folder / "transcript.json").write_text(json.dumps(transcript), encoding="utf-8")
            if summary:
                (folder / "summary.md").write_text("# Review summary\n", encoding="utf-8")
            return folder

        cases = [
            (base / "does-not-exist", "Run folder not found"),
            (make("no-transcript"), "no transcript.json"),
            (make("bad-json", raw="{not json"), "not valid UTF-8 JSON"),
            (make("standalone", {**good, "schema": "screening-session/0.3"}), "Only Business Central runs"),
            (make("no-app", {k: v for k, v in good.items() if k != "bc_application_no"}), "application number"),
            (make("bad-session", {**good, "session_id": "not-a-guid"}), "valid session_id"),
            (make("no-turns", {k: v for k, v in good.items() if k != "turns"}), "missing status, mode"),
            (make("blocked", {**good, "status": "blocked"}), "blocked before the interview"),
            (make("no-summary", good, summary=False), "no summary.md"),
        ]
        for folder, message in cases:
            with self.subTest(folder=folder.name):
                FakeBusinessCentral.calls.clear()
                code, output = self.run_resync("--bc-resync", str(folder), **self.bc_environment())
                self.assertEqual(code, 1, output)
                self.assertIn(message, output)
                self.assertNotIn("Traceback", output)
                self.assertEqual(FakeBusinessCentral.calls, [])
        self.assertEqual(FakeModel.calls, [])

    def test_s3_cli_rejects_conflicting_options(self):
        folder = str(self.tmp)
        cases = [
            (("--bc-resync", folder, "--bc-app-no", "APP-TEST-001"), "--bc-resync takes only a run folder"),
            (("--bc-resync", folder, "--role", "Analyst"), "--bc-resync takes only a run folder"),
            (("--bc-overwrite", "--role", "Analyst", "--resume", str(RESUME)), "--bc-overwrite applies only"),
            (("--role", "Analyst"), "--role and --resume are required"),
        ]
        for args, message in cases:
            with self.subTest(args=args):
                code, output = self.run_resync(*args)
                self.assertEqual(code, 2, output)
                self.assertIn(message, output)
        self.assertEqual(FakeModel.calls + FakeBusinessCentral.calls, [])

    def test_s3_readme_documents_behaviors(self):
        readme = (HERE / "README.md").read_text(encoding="utf-8")
        for phrase in ("--bc-resync", "--bc-overwrite", "no model calls", "Completed for another",
                       "summary.md", "BC_FIELD_TRANSCRIPT"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, readme)

    # --- S4: sandbox response shape and the optional BC_FIELD_SYNC_MESSAGE ---

    def bc_environment_with_note(self):
        return {**self.bc_environment(), "BC_FIELD_SYNC_MESSAGE": "syncNote"}

    def notes(self):
        return [(call["payload"]["syncStatus"], call["payload"].get("syncNote")) for call in self.bc_calls("PATCH")]

    def test_s4_fake_lookup_matches_masked_sandbox_shape(self):
        from bc_client import BCClient

        FakeBusinessCentral.mode = "sandbox_shape"
        client = BCClient.from_env(self.bc_environment())
        result, headers = client._api_request(
            "GET", client.collection_url + "?%24filter=applicationKey+eq+%27APP-TEST-001%27&%24top=2")
        entity = result["value"][0]
        self.assertIsNone(headers.get("ETag"))  # The sandbox sent no ETag header, only @odata.etag.
        # Same structure as the masked 2026-12-17 lookup: six string properties ...
        self.assertEqual({key: type(value).__name__ for key, value in entity.items() if "@odata." not in key}, {
            "applicationKey": "str", "lastSyncedAt": "str", "screeningMode": "str",
            "screeningSessionGuid": "str", "syncNote": "str", "syncStatus": "str"})
        # ... and exactly these annotations (no stream media ETag).
        self.assertEqual(sorted(key for key in entity if "@odata." in key), sorted([
            "@odata.editLink", "@odata.etag", "@odata.id", "@odata.type", "syncStatus@odata.type",
            "screeningSessionGuid@odata.type", "lastSyncedAt@odata.type",
            "summaryStream@odata.mediaEditLink", "summaryStream@odata.mediaReadLink",
            "transcriptStream@odata.mediaEditLink", "transcriptStream@odata.mediaReadLink"]))
        self.assertEqual(entity["lastSyncedAt@odata.type"], "#DateTimeOffset")
        self.assertEqual(entity["screeningSessionGuid@odata.type"], "#Guid")
        self.assertEqual(entity["lastSyncedAt"], "0001-01-01T00:00:00Z")
        relative = f"companies({FakeBusinessCentral.company_id})/syntheticScreenings('APP-TEST-001')"
        self.assertEqual((entity["@odata.editLink"], entity["@odata.id"]), (relative, relative))
        collection = urlsplit(client.collection_url).path
        for stream in ("summaryStream", "transcriptStream"):
            for kind in ("mediaEditLink", "mediaReadLink"):
                link = urlsplit(entity[f"{stream}@odata.{kind}"])
                self.assertEqual(link.scheme, "http")  # Absolute link, as in the sandbox.
                self.assertEqual(link.path, collection + f"('APP-TEST-001')/{stream}")
        record = client.get_application(FakeBusinessCentral.application_no)
        self.assertEqual(urlsplit(record.entity_url).path, collection + "('APP-TEST-001')")
        self.assertEqual(record.etag, 'W/"entity-1"')

    def test_s4_sandbox_shape_end_to_end_with_sync_message(self):
        FakeBusinessCentral.mode = "sandbox_shape"
        code, output, transcript, summary = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, **self.bc_environment_with_note())
        self.assertEqual(code, 0, output)
        self.assertEqual(self.notes(), [("In Progress", ""), ("Completed", "")])
        uploads = self.bc_calls("STREAM")
        record_path = urlsplit(self.bc_calls("PATCH")[0]["path"]).path
        self.assertEqual([call["path"] for call in uploads],
                         [record_path + "/transcriptStream", record_path + "/summaryStream"])
        self.assertTrue(all(call["if_match"] == 'W/"entity-1"'
                            for call in self.bc_calls("PATCH") + uploads))  # Record ETag everywhere.
        self.assertFalse(any("lastSyncedAt" in call["payload"] for call in self.bc_calls("PATCH")))
        self.assertEqual(FakeBusinessCentral.remote_synced_at, "2026-12-17T10:00:00Z")
        self.assertEqual(transcript["bc_sync"]["status"], "synced")

    def test_s4_sync_message_unset_keeps_payload_unchanged(self):
        code, output, transcript, _ = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, **self.bc_environment())
        self.assertEqual(code, 0, output)
        self.assertTrue(self.bc_calls("PATCH"))
        for call in self.bc_calls("PATCH"):
            self.assertEqual(set(call["payload"]), {"syncStatus", "screeningMode", "screeningSessionGuid"})

    def test_s4_sync_failure_sends_redacted_note_then_success_clears_it(self):
        FakeBusinessCentral.mode = "summary_conflict"
        code, output, first, _ = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, **self.bc_environment_with_note())
        self.assertEqual(code, 1, output)
        status, note = self.notes()[-1]
        self.assertEqual(status, "Error")
        self.assertTrue(note.startswith("Sync failed: Business Central request failed (HTTP 412)."), note)
        self.assertLessEqual(len(note), 250)
        for leaked in ("synthetic provider detail", "synthetic-only", "mock-token", "http://", "Traceback"):
            self.assertNotIn(leaked, note)
        self.assertEqual(FakeBusinessCentral.remote_sync_note, note)

        FakeBusinessCentral.mode = "normal"
        FakeBusinessCentral.calls.clear()
        code, output = self.run_resync("--bc-resync", str(self.latest_run_folder()),
                                       **self.bc_environment_with_note())
        self.assertEqual(code, 0, output)
        self.assertEqual(self.notes(), [("Completed", "")])
        self.assertEqual(FakeBusinessCentral.remote_sync_note, "")

    def test_s4_local_error_outcomes_explain_the_error_status(self):
        cases = [
            ("unauthorized", "Model error: Model request failed (HTTP 401)."),
            ("review_unauthorized", "The review summary could not be generated; the fallback summary was uploaded."),
        ]
        for model_mode, expected in cases:
            with self.subTest(model_mode=model_mode):
                FakeModel.mode = model_mode
                FakeBusinessCentral.calls.clear()
                code, output, transcript, _ = self.run_poc(
                    "--bc-app-no", FakeBusinessCentral.application_no, **self.bc_environment_with_note())
                self.assertEqual((code, transcript["bc_sync"]["status"]), (1, "synced"), output)
                status, note = self.notes()[-1]
                self.assertEqual(status, "Error")
                self.assertTrue(note.startswith(expected), note)
                self.assertNotIn("test-key-123", note)
                self.assertNotIn("provider-only detail", note)

    def test_s4_skipped_clears_the_note(self):
        FakeBusinessCentral.remote_sync_note = "Sync failed: an older problem."
        code, output, transcript, _ = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, answers="", **self.bc_environment_with_note())
        self.assertEqual(code, 0, output)
        self.assertEqual(self.notes(), [("In Progress", ""), ("Skipped", "")])
        self.assertEqual(FakeBusinessCentral.remote_sync_note, "")

    def test_s4_safe_sync_message_redacts_and_caps(self):
        from bc_client import SYNC_MESSAGE_LIMIT, safe_sync_message

        self.assertEqual(SYNC_MESSAGE_LIMIT, 250)
        raw = ("Sync failed:\n  Traceback (most recent call last)\r\n\tBearer eyJsecret.token.value "
               "https://login.example.invalid/tenant?x=1 {00000000-0000-0000-0000-000000000001} "
               "synthetic-only " + "z" * 400)
        note = safe_sync_message(raw, ("synthetic-only",))
        self.assertEqual(len(note), 250)
        self.assertTrue(note.endswith("..."))
        for leaked in ("\n", "\r", "\t", "eyJsecret", "https://", "login.example", "00000000-", "synthetic-only"):
            self.assertNotIn(leaked, note)
        self.assertIn("Bearer <redacted>", note)
        self.assertIn("<url>", note)
        self.assertIn("<id>", note)
        self.assertIn("<redacted>", note)
        self.assertEqual(safe_sync_message(""), "")
        self.assertEqual(safe_sync_message(None), "")
        self.assertEqual(safe_sync_message("x" * 250), "x" * 250)

    def test_s4_patch_metadata_caps_and_redacts_the_note(self):
        from bc_client import BCClient

        client = BCClient.from_env(self.bc_environment_with_note())
        self.assertTrue(client.sync_message_enabled)
        record = client.get_application(FakeBusinessCentral.application_no)
        client.patch_metadata(record, "Error", "technical", "00000000-0000-0000-0000-0000000000bb",
                              "Sync failed: synthetic-only " + "w" * 500)
        note = self.bc_calls("PATCH")[-1]["payload"]["syncNote"]
        self.assertLessEqual(len(note), 250)
        self.assertNotIn("synthetic-only", note)  # The client secret is never echoed.

    def test_s4_sync_message_mapping_is_optional_but_validated(self):
        from bc_client import BCClient, BCError

        self.assertFalse(BCClient.from_env(self.bc_environment()).sync_message_enabled)
        with self.assertRaises(BCError):
            BCClient.from_env({**self.bc_environment(), "BC_FIELD_SYNC_MESSAGE": "<sync message property>"})
        client = BCClient.from_env(self.bc_environment())
        record = client.get_application(FakeBusinessCentral.application_no)
        client.patch_metadata(record, "Error", "technical", "00000000-0000-0000-0000-0000000000bb", "ignored")
        self.assertNotIn("syncNote", self.bc_calls("PATCH")[-1]["payload"])

    def test_s4_readme_documents_behaviors(self):
        readme = (HERE / "README.md").read_text(encoding="utf-8")
        for phrase in ("BC_FIELD_SYNC_MESSAGE", "250 characters", "cleared", "redacted", "read-only"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, readme)

    def test_s5_uploaded_streams_are_what_the_bc_downloads_return(self):
        """S5 downloads return the stored bytes unchanged: the summary must be the exact summary.md bytes, and the
        transcript is the upload-time snapshot (no bc_sync block, no resume text), not the final local file."""
        FakeBusinessCentral.mode = "sandbox_shape"
        code, output, transcript, _ = self.run_poc(
            "--bc-app-no", FakeBusinessCentral.application_no, **self.bc_environment_with_note())
        self.assertEqual(code, 0, output)
        folder = self.latest_run_folder()
        uploads = {call["stream"]: call["content"] for call in self.bc_calls("STREAM")}
        self.assertEqual(uploads["summaryStream"], (folder / "summary.md").read_bytes())  # Byte-identical.
        sent = json.loads(uploads["transcriptStream"].decode("utf-8"))
        self.assertNotIn("bc_sync", sent)
        self.assertIn("bc_sync", transcript)  # The local file gains bc_sync after the upload, so it differs.
        self.assertNotIn("resume_text", sent["candidate"])
        self.assertNotIn(transcript["candidate"]["resume_text"], uploads["transcriptStream"].decode("utf-8"))

    def test_s6_design_notes_exist_are_linked_and_hold_no_secrets(self):
        """S6 is docs only: both design notes exist, start with a purpose line, are linked from the README and
        keep the no-SAS / placeholder rules (no signatures, keys or connection strings)."""
        readme = (HERE / "README.md").read_text(encoding="utf-8")
        for name, phrases in (("AZURE_BLOB_DESIGN.md", ("No SAS", "Entra", "reference", "Retention", "sha256")),
                              ("COPILOT_MCP_READINESS.md", ("read-only", "Discover Read-Only Objects",
                                                            "signed-in user", "Sandbox test plan"))):
            with self.subTest(note=name):
                text = (HERE / name).read_text(encoding="utf-8")
                self.assertTrue(text.splitlines()[2].startswith("> Purpose:"))
                self.assertIn(name, readme)
                for phrase in phrases:
                    self.assertIn(phrase.lower(), text.lower())
                for forbidden in ("sig=", "AccountKey=", "SharedAccessSignature=", "sv=20"):
                    self.assertNotIn(forbidden, text)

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
