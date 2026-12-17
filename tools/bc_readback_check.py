"""Read-only check: read a BC application's screening fields back and compare them with a local output folder.

Usage (same PowerShell window as the BC_* variables):
    python .\tools\bc_readback_check.py <application-number> <poc_outputs folder>
Prints only statuses, sizes and match results; never the token, secret or the transcript/summary text.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # project root, for bc_client
import bc_client  # noqa: E402
from bc_client import BCClient, BCError  # noqa: E402


def main():
    if len(sys.argv) != 3:
        print("Usage: python .\tools\bc_readback_check.py <application-number> <poc_outputs folder>")
        return 2
    app_no, folder = sys.argv[1], Path(sys.argv[2])
    local = json.loads((folder / "transcript.json").read_text(encoding="utf-8"))
    local_summary = (folder / "summary.md").read_bytes()
    try:
        client = BCClient.from_env()
        record = client.get_application(app_no)
        fields = client.config.fields
        entity = record.entity
        print("status:     ", entity.get(fields["status"]))
        print("mode:       ", entity.get(fields["mode"]), "| local:", local.get("mode"))
        print("session id matches local:", str(entity.get(fields["session_id"])).lower() == str(local.get("session_id")).lower())
        if "sync_message" in fields:  # Optional BC_FIELD_SYNC_MESSAGE; the note is already redacted by the client.
            print("sync message:", repr(entity.get(fields["sync_message"])))
        for key in ("transcript", "summary"):
            if key not in fields:  # BC_FIELD_TRANSCRIPT is optional; unset keeps the transcript local only.
                print(f"{key}: not configured (kept local only)")
                continue
            link = entity.get(fields[key] + "@odata.mediaReadLink")
            url = bc_client._resolve_odata_link(link or "", client.service_url, client.config.api_base)
            if not url:
                print(f"{key}: no read link")
                continue
            body, _ = client._read_request("GET", url, None, {
                "Authorization": "Bearer " + client._get_access_token(), "Accept": "*/*"})
            if key == "summary":
                print(f"summary:     {len(body)} bytes | identical to local summary.md: {body == local_summary}")
            else:
                try:
                    sent = json.loads(body.decode("utf-8"))
                except ValueError:
                    print(f"transcript:  {len(body)} bytes | not valid JSON")
                    continue
                print(f"transcript:  {len(body)} bytes | application no. matches: {sent.get('bc_application_no') == app_no}"
                      f" | session matches: {sent.get('session_id') == local.get('session_id')}"
                      f" | turns match local: {sent.get('turns') == local.get('turns')}"
                      f" | resume text absent: {'resume_text' not in sent.get('candidate', {})}")
    except BCError as exc:
        print("BC error:", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
