# AI Screening progress

> Purpose: Compact state and handoff for the next session.

## Nothing Goes Out rule (applies to every session and edit)

1. **Never commit, push, paste or publish:** API keys, tokens, passwords, `.env` files, `poc_outputs/`, real candidate data, or internal/proprietary company details (internal gateway URLs and model/deployment names, company standards or docs, internal ERP object IDs/names, customer or tenant details, local user paths).
2. **Internal details live only in local, ignored files:** `PRIVATE_NOTES.md` (gateway values, standards check, ERP pointers) and the research docs listed in `.gitignore`. Tracked files use placeholders such as `https://<your-apim-name>.azure-api.net/openai/v1`.
3. **Before every commit/push:** run `git status`, `git diff --cached --stat` and `git diff --cached`; confirm only intended, public-safe files are staged, and that nothing ignored was force-added. Never use `git add -f` on ignored files.
4. **Keep company work private unless explicitly cleared** by the owner. If anything internal is ever pushed, stop, make the repo private, tell the owner, and clean history before continuing.

## Current phase & version

**Phase 2 (V1) started 2026-12-18:** P2-S1 (local browser interview) is done and owner-verified against the real gateway. P2-S2 (invites, endings, sync with retry) is built and tested locally and awaits the owner's review, including a sandbox sync. P2-S3 has not started. See the last two sections.

`POC` · `v0.3-poc` remains complete and verified · local `v0.4-poc` adds an opt-in Business Central client that writes status, transcript JSON and summary to the application record; a synthetic sandbox write and readback were verified on 2026-12-17, while least-privilege permissions and recovery remain unverified. Plan v3 slices S1 (sync hardening, optional transcript upload), S2 (interview edge cases) and S3 (rerun guard, `--bc-resync`) are done and mock-tested (2026-12-17). S4 is done: the BC extension sync timestamp and message fields were published to the sandbox by the owner and their masked shape checked, and the client supports the optional `BC_FIELD_SYNC_MESSAGE`. The owner verified S4 in the sandbox (status `Completed`, empty sync message, transcript and summary readback matching local). S5 (read-only AI Screening UI in the BC extension) was published and verified by the owner in the sandbox, including a byte-identical summary download. S6 (docs only) adds `AZURE_BLOB_DESIGN.md` and `COPILOT_MCP_READINESS.md`; plan v3 is complete. `--mode hr` live-tested; the updated ≤220-word, three-section `summary.md` layout verified live and in 18 unit tests; v0.3 code review complete and pushed to GitHub. Codex CLI is the active workflow tool. This is not a production deployment.

## Confirmed decisions

- Active workflow tool: Codex CLI.

- Expect about 10–20 applications per role, up to about 100.
- Upload a test résumé, let the LLM lead the Q&A, and capture the transcript and summary for the owner's review.
- HR focuses on candidate experience, coordination, later evaluation and closing.
- Defer fixed questions, AI résumé screening and deeper HR integration. Keep only basic error handling and no lost applications for V1; see [V1_CHECKLIST.md](V1_CHECKLIST.md).
- Use synthetic data and non-production environments. No automated hiring decision.
- POC implementation: Python standard library, a configurable OpenAI-compatible endpoint (`POC_WIRE_API` = `chat/completions` default or `responses`; `POC_API_KEY_HEADER` default `Authorization: Bearer`), and local files in ignored `poc_outputs/`. Optional text-based PDF extraction uses pinned `pypdf`; text/Markdown needs no packages.
- Trial target: a company Azure APIM gateway using the `responses` wire API, the `Ocp-Apim-Subscription-Key` header and the gateway's routine (lowest-cost) model. Exact values are in local `PRIVATE_NOTES.md`.
- The résumé supplies context for dynamic questions, not a résumé score. The review summarizes answer evidence for the owner.
- v0.2 interview shape: one planning call picks `--topics` (default 3) distinct role-relevant résumé topics; the script asks one opening question per topic plus up to `--follow-ups` (default 1) follow-ups; the model may answer `[[NEXT_TOPIC]]` to skip remaining follow-ups. Unusable plan → generic topics. "Templates" are built-in question styles per topic type, not a fixed question bank.
- v0.3 `--mode`: `technical` (default; skills, projects, debugging, trade-offs), `hr` (non-technical: motivation, work style, collaboration, communication, ownership, practical role expectations), `mixed` (both; each topic labelled `technical`/`hr`, question style chosen per topic). Guardrails identical in every mode: no scoring/ranking/hiring recommendation, no protected-trait, unrelated-personal or salary-history questions, no "culture fit" judgments.
- Transcript schema `screening-session/0.3`: top-level `mode`, generic `job`, `candidate` (file name only, no local path), `plan.topics[]` with `type`, `turns[]` with `topic_id`/`kind`. A `0.2` transcript without `mode`/`type` reads as `technical`. `summary.md` starts with `Interview mode: <mode>`, then a ≤220-word review in three sections: `## Quick takeaway` (1–2 neutral sentences), `## Evidence by topic` (one bullet per topic: `**<Topic> (Q…):** shown vs. unaddressed/resume-only`), `## Suggested follow-up` (2–3 bullets). Same grounding rules: resume claims vs. answers, no invented evidence, unanswered turns marked, no scoring/ranking/hiring advice/personality or "culture fit" labels/protected traits. Any mapping to internal ERP objects lives only in local `PRIVATE_NOTES.md`.
- Optional Business Central sync: standalone sessions retain `screening-session/0.3` and `v0.3-poc`; `--bc-app-no` opts into `screening-session/0.4`, `v0.4-poc` and a session GUID. Only configured metadata fields, a transcript JSON copy and `summary.md` bytes are sent. The transcript copy carries `bc_application_no` and `session_id`, and omits `candidate.resume_text` and local `bc_sync` state (owner request, 2026-12-17). Résumé text is never sent. Credentials, API routes and property mappings come from environment configuration.
- Sync status mapping: normal completion or user `done`/`exit` with a saved summary → `Completed`; `done`/`exit` with no answers → `Skipped` (no review call, S2); Ctrl+C/EOF → `Skipped`; model, network or BC failure → `Error`. Local files are retained on integration errors. Since S1, file and unexpected interview errors also map to `Error` (re-raised after sync), and a failed or interrupted sync makes a best-effort `Error` write and records `error_status_written`. `BC_FIELD_TRANSCRIPT` is optional: unset keeps the transcript local. The client uses entity ETags for metadata `PATCH`; transcript and summary stream writes use `PATCH` with the stream media ETag, or the record ETag when BC publishes none. It fails closed when edit-link metadata is missing or unsafe. Sandbox finding (2026-12-17): a lookup returned relative edit links `companies(<id>)/<entitySet>('<key>')`, absolute stream media edit links and no stream media ETags. The client now resolves relative links from the OData service root (the route before `companies({company_id})`, the folder of `$metadata`), sends stream writes as `PATCH`, and uses the record ETag when no media ETag is published. A successful sandbox write and readback were then verified. First accepted sandbox sync (2026-12-17, synthetic application): BC returned success for the `In Progress` metadata update, transcript and summary stream `PATCH`es (record-ETag `If-Match`) and the final `Completed` update; readback then matched: status `Completed`, mode and session GUID equal local values, the stored transcript carries the application number, session GUID and identical turns without résumé text, and the stored summary is byte-identical to `summary.md`. Least-privilege permissions and recovery remain unverified.

## Open questions

- Provider: trial gateway/model confirmed working (including `store: false`). Still open: gateway-owner approval for using the pilot key from this script, and the long-term provider/cost choice beyond the POC.
- Future hosting, support and recovery remain open; this POC only checkpoints local interview work, without application ingestion.
- `--mode mixed` live testing remains deferred pending HR feedback. For `v0.4-poc`, implementation and fake-server tests are complete locally; exact published metadata, stream `If-Match` behavior, permissions and deployment still require an approved non-production sandbox. Internal implementation mappings stay in ignored local notes.

## Done / next

- **Done (P2-S2, 2026-12-18, local only):** invite and clean-up API with a service key, 7-day expiry, reissue, finish early, abandoned interviews, shared review, and sync with retry through the existing `sync_to_bc()`. 79 existing tests unchanged (78 pass, one PDF skip) plus 49 web tests. **Next:** owner review and one synthetic sandbox sync from the web flow, then P2-S3.
- **Done (P2-S1, 2026-12-18, local only):** shared resumable step engine, candidate web page, SQLite session store and hand-made links. 79 existing tests unchanged (78 pass, one PDF skip) plus 25 web tests. **Next:** owner review and a live synthetic browser run, then P2-S2.
- **Done (v0.4-poc S6, 2026-12-17, docs only):** `AZURE_BLOB_DESIGN.md` (transcripts to a private container, Entra ID with shared key disabled and no SAS, write-once uploads with a SHA-256 check, a BC reference field, retention through lifecycle rules) and `COPILOT_MCP_READINESS.md` (BC MCP facts from Microsoft Learn; gaps: a separate read-only API page with the summary as capped text, a read-only MCP configuration, agent guardrails, a sandbox test plan), linked from the README. One `test_s6_*` doc test; 79 tests (78 pass, one PDF skip). Plan v3 S1–S6 complete. **Next:** owner decisions on the open questions in both notes; sandbox `--bc-resync`; least-privilege permissions.
- **Done (v0.4-poc S5, 2026-12-17, local compile only; sandbox-verified by the owner):** The BC extension gains a read-only AI Screening UI: a list on the requisition page (status, mode, sync time and message, has summary/transcript; view, download `.md`/`.json` and open-application line actions), an AI Screening group and actions on the application card, a multi-line summary viewer and an assignable view permission set. Downloads stream the stored bytes unchanged. The extension was backed up first; the `alc` compile has 0 errors and 0 warnings. One new Python test proves the uploaded summary is the exact `summary.md` bytes; 78 tests (77 pass, one PDF skip). **Owner next:** publish, assign the permission set, click each action on the synthetic record, and compare the downloaded summary hash with `summary.md`.
- **Done (v0.4-poc S4 part 2, 2026-12-17, mock-tested):** The fake BC server mirrors the masked sandbox lookup (synthetic names), including the read-only timestamp. Optional `BC_FIELD_SYNC_MESSAGE` sends a note that is cleared on start/`Completed`/`Skipped`, and on `Error` holds the local cause or `Sync failed: ...`. Notes are redacted and capped at 250 characters; the payload is unchanged when the variable is unset. 10 `test_s4_*` tests; 77 tests (76 pass, one PDF skip). **Owner next:** a live run with the variable set, then S5.
- **Done (v0.4-poc S4 part 1, 2026-12-17, local only):** The BC extension adds a server-set sync timestamp (updated when the screening status changes) and a sync message field, both exposed by the API. The extension was backed up first, and the local AL compile is clean. `tools/bc_link_check.py` now prints property names and types only. Exact objects and versions are in the ignored local notes. **Owner next:** publish to the sandbox and run `bc_link_check.py`; then S4 part 2 (client) follows.
- **Done (v0.4-poc S3, 2026-12-17, mock-tested):** A record already `Completed` by another session blocks a run before the interview and before the final writes. In both cases nothing is written; `--bc-overwrite` lifts the block. `--bc-resync <run folder>` re-syncs a saved run in one attempt, with no model calls, reusing the recorded status, and gives clear errors for bad folders. `bc_sync.source` is `interview` or `resync`. The fake BC server now keeps the record's status and session. 13 `test_s3_*` tests; 67 tests (66 pass, one PDF skip). Next: S4.
- **Done (v0.4-poc S2, 2026-12-17, mock-tested):** `done`/`exit` with no answers makes no review call and maps to BC `Skipped`. `[[NEXT_TOPIC]]` is ignored on openings (marker removed, one retry, then a generic opening) and detected anywhere in follow-ups. Answers over 4,000 characters are cut, with a notice and `answer_truncated_from`. Question lines show `Topic X of Y`. 11 `test_s2_*` tests, including a README coverage check. 54 tests (53 pass, one optional PDF skip). Next: S3.
- **Done (v0.4-poc S1, 2026-12-17, mock-tested):** One `sync_to_bc()` closes out the BC record on every exit path: Ctrl+C or EOF during sync, a second Ctrl+C, `OSError` or unexpected errors during the interview, and Ctrl+C during setup. `bc_sync` records `attempted_status`, `transcript` and `error_status_written` on failure, and `remote_status`, `transcript` and `synced_at_utc` on success. `BC_FIELD_TRANSCRIPT` is optional, with a notice when unset. 43 tests (42 pass, one optional PDF skip). Next: S2 flow edge cases → S3 resync and overwrite guard → S4 BC extension sync fields → S5 BC extension AI Screening UI → S6 Azure Blob and Copilot Studio/MCP design notes (plan in `V1_CHECKLIST.md`).
- **Done (v0.4-poc, local implementation):** Added stdlib-only `bc_client.py`, optional `--bc-app-no` sync, schema/session GUID handling, conditional status updates, transcript and summary stream uploads and mocked BC behavior/failure tests. No successful end-to-end sandbox write or published stream behavior is verified. See README for placeholder configuration and ignored local docs for the design handoff.

- **Done:** Added `screening_poc.py`, `README.md`, a fictional `test_resumes/sample_resume.md`, optional `requirements-pdf.txt`, and `.gitignore`. The terminal loop accepts a role/file, handles blank answers and `done`/`exit`, and checkpoints questions/answers to `transcript.json` with a `summary.md` review or explicit fallback. Model/network, file and interruption errors print clear messages.
- **Done (gateway support):** Added `POC_WIRE_API` (Responses API via stdlib `urllib`) and `POC_API_KEY_HEADER` (raw-key custom header, validated header name, single-line key). HTTPS-for-remote, redirect blocking, no-secret logging and synthetic-only use unchanged. Internal coding standards checked; applicable subset recorded in `PRIVATE_NOTES.md`.
- **Done (live trial, 2026-12-07):** Ran `Junior Python Developer` with `test_resumes/sample_resume.md` on the gateway's routine model via the APIM `responses` endpoint. `transcript.json` and `summary.md` were generated cleanly under `poc_outputs/` and reviewed by the owner. **`v0.1-poc` now has a working, tested end-to-end terminal flow.**
- **Done (public-safety cleanup, 2026-12-07):** Added the Nothing Goes Out rule (here and in `AGENTS.md`). Removed internal gateway, model, ERP and path details from tracked files into ignored `PRIVATE_NOTES.md`. Listed internal research docs and `docs/` in `.gitignore`. Scan of the two original pushed commits found no keys, tokens or real candidate data.
- **Done (v0.2-poc, 2026-12-08, local only):** Topic plan + per-topic follow-up limits (`--topics`, `--follow-ups`), question-style templates, `[[NEXT_TOPIC]]` skip, topic-grouped review, transcript schema 0.2. Added synthetic `test_resumes/sample_resume_data_analyst.md` and a text-based `.pdf` rendering of it. Added `test_screening_poc.py` (stdlib `unittest`, fake model server, runs a temp copy of the script so no repo outputs).
- **Done (history cleanup, by 2026-12-10):** Owner replaced the public history with a single clean commit (`v0.2-poc: breadth-before-depth screening POC`) and pushed it. It tracks only the 11 public-safe files (`.gitignore`, `AGENTS.md`, `PROGRESS.md`, `README.md`, `V1_CHECKLIST.md`, `requirements-pdf.txt`, `screening_poc.py`, `test_screening_poc.py`, three synthetic résumés).
- **Done (v0.2-poc live verification, Windows):** `python -m unittest -v test_screening_poc` passed on the owner's Windows machine, and a live gateway trial with `test_resumes/sample_resume_data_analyst.pdf` planned 3 distinct topics, kept follow-ups on topic, and produced clean `transcript.json` and `summary.md`.
- **Done (v0.3-poc, 2026-12-10, local only):** Added `--mode technical|hr|mixed` (mode-specific planning focus, per-topic-type question styles, typed fallback topics), recorded `mode` and topic `type` in transcript schema 0.3, `Interview mode:` line in `summary.md`, and mode tests in `test_screening_poc.py` (17 tests).
- **Done (v0.3 `--mode hr` live test, 2026-12-10):** Owner confirmed non-technical topic planning and neutral evidence extraction work well; feedback was that `summary.md` paragraphs were dense to scan.
- **Done (summary layout, 2026-12-10, local only):** `REVIEW_PROMPT` now asks for ≤220 words in three fixed sections (Quick takeaway / Evidence by topic bullets / Suggested follow-up); safety and grounding rules unchanged. Header line `Interview mode: <mode>` unchanged. Added a review-layout test (18 tests).
- **Complete (v0.3-poc sign-off, 2026-12-14):** `--mode hr` and the updated ≤220-word, three-section `summary.md` layout verified live; the layout is covered by 18 unit tests. Full code review completed and release pushed to GitHub. Codex CLI is the active workflow tool.
- **Deferred pending HR feedback:** live-test `--mode mixed` and ERP integration. Also deferred: HR-approved fixed question bank and AI résumé screening.

## Validation and limits

- Verified runtime: `python --version` → Python 3.12.10.
- Verified syntax command: `python -c "import ast; from pathlib import Path; p = Path('screening_poc.py'); ast.parse(p.read_text(encoding='utf-8'), filename=str(p)); print('Syntax OK: screening_poc.py')"` → `Syntax OK: screening_poc.py`.
- Summary-layout change, local checks (cloud sandbox, not Windows): 18 tests OK on Python 3.12 with pinned `pypdf` (1 skipped), without `pypdf` (2 skipped) and on Python 3.13. The new test checks the review prompt's three headings in order, the 220-word limit and every guardrail phrase, and that `summary.md` starts with the mode line followed by `## Quick takeaway`. The model's actual adherence to the layout is only verifiable live.
- v0.3 local checks (cloud sandbox, not Windows): `python -m unittest -v test_screening_poc` → 17 tests OK on Python 3.12 with pinned `pypdf==5.1.0` (1 skipped: the no-pypdf case), OK without `pypdf` (2 skipped) and on Python 3.13 with a newer `pypdf`. Mode tests check topic types, mode-specific plan text and question styles, guardrail text in plan/interview/review prompts for every mode, the `Interview mode:` summary line, typed fallback topics and invalid-mode rejection (exit 2, no model call). The new tests caught a bug before release (mode not passed to plan parsing), now fixed. Also covers topic plan/dedupe/limit, opening + follow-up pattern, `[[NEXT_TOPIC]]` skip, fallback plan, `--topics`/`--follow-ups` limits, `done`, end-of-input, both wire APIs and key headers, `store: false`, missing/empty/oversized/unsupported files, text/blank/encrypted PDFs, config errors, 307 redirect blocked, 401 without provider body, key never printed. Coverage not measured.
- Live gateway: v0.1 Markdown interview, v0.2 PDF interview and v0.3 `--mode hr` interview completed and owner-reviewed; v0.2 unit tests passed on Windows. `--mode mixed` not yet live-tested (deferred).
- v0.4 behavior evidence (TST-01/02): the fake-server suite covers lookup, entity `If-Match`, stream `PATCH` with media or record `If-Match`, BC-shaped relative links from the service root, transcript-then-summary-before-terminal-status ordering, transcript content without résumé text, an immediate warning when BC setup fails before the interview, completion/interruption/error mappings (including a direct `KeyboardInterrupt` regression), relative and full same-origin entity/media edit links, normalized OData path spellings, cross-host/credential/query/fragment/path-traversal rejection, missing stream metadata, redirect blocking, error redaction and local-output retention. A bounded retry for transient Windows file-replace locks also has a regression test. `python -m unittest -v test_screening_poc` runs 67 tests (66 pass, one optional PDF test skipped) after S3; `py_compile` and the syntax check pass. S1 adds Ctrl+C during sync, a second Ctrl+C, a summary 412 after the transcript upload, a file error, Ctrl+C during setup, an optional transcript field and config validation. These local checks do not verify published BC metadata, successful stream writes or permissions. Changed-code coverage remains unmeasured; see D05/TST-03 in local standards notes.
- No credentials are stored. Set `POC_API_BASE`, `POC_WIRE_API`, `POC_API_KEY_HEADER`, `POC_MODEL` and `POC_API_KEY` in the terminal process environment only.
- Local files are not encrypted and may be synced by OneDrive. Model output needs human review. Disk/permission failures cannot guarantee saves; long sessions remain subject to the provider's context limits.

## Pointers

- [V1_CHECKLIST.md](V1_CHECKLIST.md): current scope and deferred work.
- [README.md](README.md): PowerShell setup/run commands (placeholders), interview shape, transcript schema, test command, optional PDF install.
- [test_screening_poc.py](test_screening_poc.py): local behaviour checks (no network).
- [AGENTS.md](AGENTS.md): short agent instructions, including the Nothing Goes Out rule.
- [BC_INTEGRATION_PITFALLS.md](BC_INTEGRATION_PITFALLS.md): what broke in BC transcript sync, why, and how to catch it early; read before BC changes.
- `tools/bc_link_check.py`, `tools/bc_readback_check.py`: read-only, masked BC link and readback diagnostics.
- Local only (ignored, not in the public repo): `PRIVATE_NOTES.md` (real gateway values, internal standards check, ERP pointers), `docs/standards.md`, and the research docs `architecture.md`, `concepts.md`, `decisions.md`, `flows.md`, `manifest.md`, `onboarding.md`.

## Resume-in-new-chat rule

Read `PROGRESS.md` and `V1_CHECKLIST.md` first, then `PRIVATE_NOTES.md` if it exists locally. Follow the Nothing Goes Out rule. Ask only if blocked; update `PROGRESS.md` when milestones change and keep the checklist/version history current.

## v0.4-poc S3 rerun guard and resync (2026-12-17)

> Purpose: Record slice S3 of plan v3 (`--bc-overwrite` guard, `--bc-resync` recovery). Supersedes the S2 test counts.

- **Rerun guard:** `BCClient.completed_by_other_session()` is true when the record's status is `Completed` and its session GUID differs from this run's, or is empty or all-zero. GUID braces and letter case are ignored.
  - Checked at setup: the run stops before any model call or BC write. Local status and `bc_sync` are `blocked`, exit code 1.
  - Checked again at the start of `sync_to_bc()`: nothing is written, and no `Error` either, so the other session's record is left untouched.
  - `--bc-overwrite` lifts both checks and is recorded as `bc_sync.overwrite`. `Not Started`, `In Progress`, `Skipped` and `Error` never block.
- **`--bc-resync <run folder>`:** loads and checks a saved `screening-session/0.4` run (`load_bc_run()`).
  - Status comes from `resync_status()`: the recorded `attempted_status` or `remote_status`, otherwise derived from the session. A new `review` key (`generated` or `failed`) lets it detect a failed review.
  - It then calls `sync_to_bc(..., source="resync")`: one attempt, no `In Progress` write, no model calls, and no `POC_*` settings needed. The guard and optional transcript rules are unchanged.
  - Clear errors (exit 1, nothing contacted): missing folder, missing or invalid `transcript.json`, a standalone run, missing application number or session GUID, missing status/mode/candidate/turns, a run blocked before its interview, missing `summary.md`.
  - Conflicting CLI options exit with code 2. `--role` and `--resume` are now validated by hand, because `--bc-resync` does not need them.
- **`bc_sync` gains `source`:** `interview` or `resync`.
- **Fake BC server:** now keeps the record's status and session GUID, as real BC does after a metadata `PATCH`. It adds a `completed_after_setup` mode for a race with another session.
- **Verification:** 13 new `test_s3_*` tests:
  - the guard truth table;
  - blocked, overwrite and own-earlier-status reruns;
  - the guard at the final sync;
  - resync with zero model calls, with the recorded status kept, with the status derived, and with the transcript field unset;
  - resync blocked, then allowed with `--bc-overwrite`;
  - nine bad-folder cases and the CLI option conflicts;
  - README coverage.
- **Results:** 67 tests run (66 pass, one optional PDF test skipped); `py_compile` and the syntax check pass. Mock-only, so a sandbox resync of a synthetic record is still to be done.
- **Next:** S4 (BC extension sync fields).

## v0.4-poc S5: BC extension AI Screening UI (2026-12-17, local compile only)

> Purpose: Record slice S5 of plan v3 (read-only AI Screening UI in the BC extension). Supersedes the S4 part 2 test counts.

- **Before S5:** the owner verified S4 in the sandbox on the synthetic application: status `Completed`, sync message `''`, and the transcript and summary readback matched local. S4 is committed.
- **Backup:** the extension folder was copied outside the project before any AL edit and diff-checked. The path is in `PRIVATE_NOTES.md`.
- **New extension objects** (all read-only; exact IDs and names are in `PRIVATE_NOTES.md`):
  - A helper codeunit:
    - has-summary and has-transcript checks (`CalcFields` + `HasValue()` on a copy, so the page's record never loads the BLOB);
    - View Summary, which reads the BLOB as UTF-8 into a viewer page;
    - Download Summary (`.md`) and Download Transcript (`.json`), which stream the stored bytes with no text encoding, so the file equals the upload.
    - Each action re-reads the stored row first. An empty BLOB shows a message instead of an empty file, and a deleted application shows a message too.
  - A list part on the requisition page. It is linked by the application's requisition field and shows No., Name, Application Status, Screening Status (styled), Mode, Synced At, Sync Message, Has Summary and Has Transcript. Line actions: View Summary, Download Summary (.md), Download Transcript (.json) and Open Application; the No. drill-down also opens the application.
  - A read-only, multi-line viewer page.
  - A page extension on the requisition card that adds the list part as the last content section.
  - A page extension on the application card that adds an "AI Screening" group: status, mode, synced at, sync message, has summary, has transcript, and the session ID as an additional field. It also adds three actions; View is promoted, to match the card's legacy promoted actions.
  - An assignable view permission set: read on the applications table, plus execute on the new codeunit and pages. It has no write access; the tool still writes through the API permission set.
- **Version:** the extension moves to the next build. The local `alc` compile reports 0 errors and 0 warnings. The first compile caught a clash between an action and a procedure named the same, which was fixed by renaming the procedure.
- **Python:** no client change. One new test, `test_s5_uploaded_streams_are_what_the_bc_downloads_return`, proves:
  - the uploaded summary is the exact `summary.md` bytes;
  - the uploaded transcript is the upload-time copy, with no `bc_sync` block and no résumé text, so a downloaded transcript differs from the final local `transcript.json` by design.
- **README:** a generic paragraph on viewing results in BC, with no object names or IDs.
- **Results:** 78 tests run (77 pass, one optional PDF test skipped); `py_compile` and the syntax check pass.
- **Owner next:**
  1. Publish the new extension version to the sandbox and assign the view permission set.
  2. Open the synthetic application's requisition and click each line action.
  3. Open the application card and check the AI Screening group and its three actions.
  4. Compare the downloaded summary with the run's `summary.md` using `Get-FileHash`; it must match exactly.
- **Then:** S6, docs only.

## v0.4-poc S6: Azure Blob and Copilot Studio / BC MCP design notes (2026-12-17, docs only)

> Purpose: Record slice S6 of plan v3, the last slice: two design notes, with no code or extension change. Supersedes the S5 test counts.

- **Before S6:** the owner verified S5 in the sandbox on the synthetic application:
  - the new extension version is published and the view permission set assigned;
  - every requisition and application-card action works;
  - the downloaded summary's SHA-256 matches `summary.md`.
  - S5 is committed.
- **`AZURE_BLOB_DESIGN.md` (tracked, placeholders only):**
  - **What moves:** the transcript moves to a dedicated private container; the summary stays in BC.
  - **Account:** shared key access disabled, so there are no account or service SAS tokens; user delegation SAS is also not used.
  - **Identities:** separate writer and reader identities with container-scoped roles (Contributor or custom for the tool, Reader for BC).
    - The tool uses a managed identity where it can, otherwise client credentials.
    - BC online has no managed identity, so it uses an app registration whose secret is kept in isolated storage.
  - **Write and read:** `If-None-Match: *` write-once uploads, with a `sha256` metadata check on resync. BC reference fields hold the storage enum, container-relative path, SHA-256 and stored-at time. BC downloads check the hash.
  - **Network:** a public endpoint with Entra and RBAC; an Azure Function proxy is the alternative if private networking is required.
  - **Retention:** lifecycle rules (cool, then delete after `<N>` days, set by HR/legal policy), plus deletion when an application is deleted or anonymized.
  - **Migration:** dual write, then cutover.
  - **Open questions:** retention, redundancy, secret storage, networking.
- **`COPILOT_MCP_READINESS.md` (tracked, placeholders only):**
  - **Platform facts (Microsoft Learn, read 2026-12-17):**
    - BC online only; the configuration page and the MCP - Admin permission set.
    - Per-API operation flags; Discover Read-Only Objects off by default; edit tools blocked unless unblocked.
    - Tool names `List_<EntitySetName>_PAG<ID>`; a 70-tool Copilot Studio limit and Dynamic Tool Mode; no ListPart/CardPart API subpages.
    - OAuth with PKCE as the signed-in user; the endpoint and headers.
    - Planned charges. The docs conflict on whether Copilot Studio needs `TenantId`.
    - Stream (BLOB) output is not documented.
  - **Gaps:**
    - The current API page is the tool's read/write page and exposes the summary only as a stream.
    - Proposal: a separate read-only API page with the summary as capped text, requisition and application numbers, status fields, and `hasTranscript`. It would exclude transcript content, résumé, contact, salary, HR remarks and the session GUID.
    - The permission set needs execute on that page.
  - **Proposed MCP configuration:** one API, read only; discovery and edit tools off; dynamic mode off; not the default configuration.
  - **Also included:** draft agent guardrails (decision support only, no ranking or hire/reject advice, no protected characteristics, cite application numbers) and a six-step sandbox test plan, including a refused write, a user without permission, and another company.
- **README:** a "Later design notes (not built)" subsection links both notes.
- **Test:** one new test, `test_s6_design_notes_exist_are_linked_and_hold_no_secrets`. It checks that the notes exist, have a purpose line and README links, contain the key topics, and hold no SAS, account-key or connection-string patterns.
- **Results:** 79 tests run (78 pass, one optional PDF test skipped); `py_compile` and the syntax check pass.
- **Plan v3 status:** S1–S6 are done. Still open:
  - a sandbox `--bc-resync` check;
  - least-privilege permissions for the app registration;
  - owner decisions on the Azure Blob and MCP open questions before any build.

## Phase 2 P2-S1: local browser interview (2026-12-18, local only)

> Purpose: Record the first Phase 2 slice: a resumable step engine, the candidate page and a local session store.

- **Approved by the owner (2026-12-18):**
  - Render Free, Neon Free Postgres, Flask and gunicorn, with plain HTML/CSS/JS from the same app; SQLite for local work and tests; BC for email and the hourly clean-up; synthetic data only.
  - Status mapping: completed is `Completed` with a review; abandoned with answers is `Skipped` with a review; abandoned with no answers is `Skipped` without one; never opened stays `Not Started`.
  - Defaults: 7-day link, resume until expiry, 3 topics with 1 follow-up, HR picks the mode.
- **Step engine (`screening_poc.py`):** `plan_topics()`, `interview_messages()`, `next_turn()`, `topic_position()` and `record_answer()` replace the loop inside `run_interview()`. The model conversation is rebuilt from the saved session, so any process can continue it. The terminal script uses the same functions.
- **Web app (`web_app.py`, `web_static/`):** the page plus `GET /api/state` and `POST /api/start`, `/api/next`, `/api/answer`. `link` makes a local link and `serve` runs the server on this computer only.
- **Store (`web_store.py`):** one SQLite row per session, keyed by the token's SHA-256 hash. Every change is one write transaction. A 240-second lease lets one request at a time call the model; a late result is dropped if the lease was lost.
- **Rules kept:** `[[NEXT_TOPIC]]`, the 4,000-character cap, all prompts and guardrails. `bc_client.py`, the rerun guard, ETag checks and the BC extension are unchanged.
- **Difference from the terminal:** `done` and `exit` are ordinary answers on the web; a finish-early button comes in P2-S2.
- **Verification:** `test_screening_poc` still runs 79 tests unchanged (78 pass, one optional PDF skip). `test_web_app` adds 25, including identical model requests from the web and terminal flows in six fake-model modes. The page was also driven in headless Edge with the fake model. No live model run yet.
- **Not built yet:** review, BC sync, link expiry, reissue, finish early and abandon (P2-S2); hosting (P2-S3); BC invite and email (P2-S4); hardening (P2-S5).
- **Open before P2-S3:** gateway approval for a hosted app, and data location (neither Render nor Neon lists a Canadian region).

## Phase 2 P2-S2: invites, endings and sync (2026-12-18, local only)

> Purpose: Record the second Phase 2 slice: invite API, expiry, reissue, finish early, abandoned interviews, review and Business Central sync with retry. Supersedes the P2-S1 test counts.

- **Before P2-S2:** the owner verified P2-S1 against the real gateway (refresh, thank-you page, no token in the server log) and committed it.
- **Invites (`web_app.py`):** `POST /api/invites` takes the application number, role, mode, PDF résumé and optional `overwrite`, and returns the link and its 7-day expiry. It does not contact Business Central, because the caller is a Business Central session.
- **Service key:** `WEB_SERVICE_KEY` (at least 32 characters) protects the invite and clean-up calls. It cannot open an interview, and link tokens cannot make service calls.
- **Reissue:** a new link cancels earlier ones for the application in the same transaction. Replacing a started or finished interview needs `overwrite`; its unsynced answers are then not sent.
- **Endings:** completed or finished early with answers is `Completed` with a review; finished early with none is `Skipped`; expired after Start is `Skipped`, with a review only if there are answers; never started leaves the record alone.
- **Finishing (`web_finish.py`):** the finished page calls `POST /api/complete`; `POST /api/sweep` or `python web_app.py sweep` closes expired interviews and retries. Limits: one attempt at a time (600-second lease), at least 10 minutes apart, 24 attempts.
- **Reused unchanged:** `bc_setup()`, `sync_to_bc()`, `bc_remote_status()`, the rerun guard, ETag checks, upload order, redacted notes and all of `bc_client.py`. `generate_review()` was moved out of `run_interview()` so the terminal and web share it.
- **Store (`web_store.py`):** new columns for expiry, application, status, due time and server-side notes. A P2-S1 database is upgraded in place.
- **Verification:** 79 existing tests unchanged (78 pass, one optional PDF skip) and 49 web tests. Eight deliberately broken rules were each caught by a test. The new screens were driven in headless Edge, and the real server was run with the fake model and fake Business Central. No live Business Central run yet.
- **For P2-S4 (Business Central side):**
  - The sync writes to the application record from its own session, so the invite and job queue code must not hold a lock on it while calling the app.
  - If HR replaces an interview that was only `In Progress`, the record keeps that status until the new candidate clicks Start. The invite action should reset it to `Not Started`.
  - A clean-up call can outlast the caller's timeout; the work still continues and is saved.
- **For P2-S5:** delete résumés and answers after a confirmed sync, including cancelled sessions, and add a way to restart a session that used all 24 attempts.
