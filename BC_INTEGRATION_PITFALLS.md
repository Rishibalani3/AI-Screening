# Business Central integration pitfalls

> Purpose: Record what broke while adding transcript sync to Business Central (BC), why, and how to catch each problem early. Read this before changing `bc_client.py`, the fake BC server in `test_screening_poc.py`, the BC extension, or the `BC_*` configuration. Placeholders only; exact internal values stay in ignored `PRIVATE_NOTES.md`.

## What changed (2026-12-17)

- **Goal:** write the interview transcript to the BC job application record, alongside the status and summary.
- **BC extension:** added a transcript BLOB field to the screening table extension and exposed it on the screening API page as a second OData stream. The exact object IDs and names are in `PRIVATE_NOTES.md`.
- **Client (`bc_client.py`):** new required `BC_FIELD_TRANSCRIPT`; `put_transcript()` shares the safety checks of `put_summary()` through `_put_stream()`.
- **Flow (`screening_poc.py`):** after the interview, it re-reads the record, uploads the transcript, re-reads it, uploads the summary, then sets the final status. Both uploads must succeed before the final status is set. The uploaded transcript adds `bc_application_no` and leaves out `candidate.resume_text` and the local `bc_sync` state.
- **Startup warning:** if BC setup fails, the warning now prints before the first question, not after the interview.
- **Link handling:** relative edit links now resolve from the OData service root. Stream writes use `PATCH`. When BC publishes no media ETag, the record ETag is used.
- **Tests:** the fake BC server now returns the link shapes a real sandbox returned.
- **Checks:** `tools/bc_link_check.py` and `tools/bc_readback_check.py` are read-only, masked diagnostics.
- **Verified:** one synthetic sandbox run wrote and read back the status, mode, session GUID, transcript and summary correctly.

## Pitfalls: symptom → cause → fix → catch it early

### 1. Setup error shown only after the whole interview
- **Symptom:** `Business Central sync failed: Set the required Business Central environment variables: BC_FIELD_TRANSCRIPT.` appears after the interview ends.
- **Cause:** the startup BC check failed, but its message was only stored in `transcript.json`, not printed.
- **Fix:** a `Warning: ...` line now prints before Q1.
- **Since S1:** `BC_FIELD_TRANSCRIPT` is optional. If it is unset, the transcript stays local and a notice prints before Q1.
- **Catch early:** if you add a new required `BC_*` variable, add it to the README example, the test `bc_environment()` helper and the owner's run script together. Mention it to the owner in the same change.

### 2. A placeholder copied literally into the environment
- **Symptom:** `Business Central field environment variables must contain JSON property names only.`
- **Cause:** `'<transcript property name>'` was set as the value. The `<`, `>` and spaces fail the property-name check.
- **Fix:** set the real API property name, which is kept in `PRIVATE_NOTES.md`.
- **Catch early:** when telling the owner which value to set, point to the exact line in `PRIVATE_NOTES.md`, or give the value. Never write a placeholder that looks like a value.

### 3. "unexpected record edit link" (the main blocker)
- **Symptom:** `Business Central returned an unexpected record edit link; update was skipped.` The lookup found the record, but no write happened.
- **Cause:** BC returns a relative `@odata.editLink` such as `companies(<id>)/<entitySet>('<key>')`. Under OData rules it is relative to the **service root**: the folder that holds `$metadata`, as shown in `@odata.context`. That is `.../api/<publisher>/<group>/<version>/`. The client resolved it against `.../companies(<id>)/` instead, which produced `companies(<id>)/companies(<id>)/...`. The collection check then rejected it, correctly.
- **Fix:** `BCClient.service_url` is now the configured route **before** its `companies({company_id})` segment.
- **Catch early:** the error text deliberately hides URLs. Run `python .\tools\bc_link_check.py "<application-number>"`. It prints the real links with the tenant, company and environment masked, plus `inside collection: True/False`.

### 4. BC publishes no media ETag for BLOB streams
- **Symptom:** after fix 3, the upload would have stopped with "did not expose a ... stream ETag".
- **Cause:** BC API pages return `<field>@odata.mediaEditLink` and `mediaReadLink` for a BLOB field, but no `<field>@odata.mediaEtag`. The record's `@odata.etag` is in the body, and there is no `ETag` header.
- **Fix:** use the media ETag if present, otherwise the record ETag from the lookup just before the upload. The client re-reads the record before every write, because each write changes the record ETag.
- **Catch early:** check the annotation list in the `bc_link_check.py` output before assuming any annotation exists.

### 5. Stream upload method
- **Cause:** Microsoft's BC docs show `PATCH` for writing stream properties. The client used `PUT`, which follows the OData spec.
- **Fix:** stream writes use `PATCH` with `Content-Type: application/octet-stream` and `If-Match`. This was verified in a sandbox.
- **Catch early:** an HTTP 405 on upload means the method is wrong. An HTTP 412 means the `If-Match` value was rejected.

### 6. Tests green, sandbox red
- **Cause:** the fake BC server was written from the same wrong assumptions as the client: relative links under the company path, a media ETag present, `PUT` accepted. So the tests confirmed the bug.
- **Fix:** the fake server now copies the real (masked) response shape. That means the route `api/<publisher>/<group>/<version>/companies({company_id})/<entitySet>`, a positional key `('<key>')`, relative entity links from the service root, absolute media links, and stream writes by `PATCH`.
- **Catch early:** when BC behaves differently from the fake, update the fake from a real masked response first, then fix the client. Never shape the fake to match the client.

### 7. BC extension edited but not in BC
- **Symptom:** missing-field or missing-stream errors after an AL change.
- **Cause:** editing the AL source does not change BC. The newest `.app` in the AL project folder showed the published build predated the edit.
- **Fix:** bump the version in `app.json` (a same-version dev publish also works in a sandbox) and publish.
- **Catch early:** check that the newest `.app` file's timestamp is later than the AL edit, or open the `.app` (a zip after its header) and search for the new field.

### 8. Single-field keys appear positionally
- BC writes a one-field key as `<entitySet>('<key>')`, not `<entitySet>(<field>='<key>')`. Path checks must accept both forms. The client builds the named form only as a fallback, when no edit link is returned.

## Before calling BC work done

1. `python -m unittest -v test_screening_poc` and the syntax check from `AGENTS.md` pass.
2. `python .\tools\bc_link_check.py "<application-number>"` shows `inside collection: True` for the edit link.
3. One synthetic sandbox run ends with `"bc_sync": {"status": "synced"}` in the local `transcript.json`.
4. `python .\tools\bc_readback_check.py "<application-number>" ".\poc_outputs\<run folder>"` shows all matches `True` and `resume text absent: True`.
5. Results are recorded in `PROGRESS.md`, `V1_CHECKLIST.md`, the six local research docs and `PRIVATE_NOTES.md`, with no tenant, company, route, property or record values in tracked files.

### 9. Rerunning an application that is already Completed
- **Risk:** a second run on the same application silently replaced an earlier `Completed` summary and session GUID.
- **Fix (S3):** the run stops before the interview (and again before the final writes) when the record is `Completed` for another or an unknown session. `--bc-overwrite` is the explicit opt-in. A blocked run writes nothing, not even `Error`.
- **Catch early:** if a run says it was blocked, read the record (`tools/bc_readback_check.py`) before using `--bc-overwrite`.

### 10. Sync note and timestamp fields (S4)
- **Shape:** both are plain string properties. The timestamp carries a `DateTimeOffset` type annotation and reads `0001-01-01T00:00:00Z` until the status first changes.
- **Rule:** never map or send the timestamp, because it is read-only and set by the extension when the status changes. A status-preserving write does not move it.
- **Catch early:** if `bc_link_check.py` does not list the note property after an AL change, the extension was not republished (see pitfall 7).

### 11. Viewing and downloading in BC (S5)
- **Expected difference:** a downloaded transcript does not match the local `transcript.json`. It is the copy taken at upload time, with no `bc_sync` block and no résumé text. Only the summary is byte-identical to `summary.md`.
- **Rule:** downloads must stream the stored BLOB with no text encoding. Only the viewer decodes it as UTF-8, and it is display only. Has-content checks run `CalcFields` on a copy of the record, so a card never holds or writes back a loaded BLOB.
- **Catch early:** if the AI Screening list or card section is missing after publishing, check the extension version and the view permission set first (see pitfall 7). An empty BLOB shows a message rather than an empty file.

## Still open

- Confirm the narrow BC permission set alone is enough (the app registration's actual permissions are unknown).
- Test recovery in the sandbox when a sync fails partway, for example after the transcript upload and before the summary. Since S1 the mocks cover it: the record is marked `Error`, and `bc_sync.transcript` and `error_status_written` show how far the sync got.
- A command to sync an already-saved run without redoing the interview: `--bc-resync <run folder>` (S3, mock-tested). A sandbox check is still open.
