# AI Screening V1 checklist

> Purpose: Keep the initial prototype small and track what moves into later versions.

**Version:** `v0.4-poc` (local implementation) · **Status:** v0.3 baseline remains complete and verified; the opt-in BC client is locally implemented and mock-tested. Published metadata, sandbox stream behavior, permissions and deployment are unverified. **Active workflow tool:** Codex CLI · **Volume:** about 10–20 applications per role, up to about 100.

## V1-Now (POC)

Checked items indicate implementation or verification as stated; live-model evidence is recorded for the relevant trials below.

- [x] Accept a role title and synthetic test résumé file path; UTF-8 text/Markdown plus optional text-based PDF extraction.
- [x] Implement model-led, resume-context job-related terminal Q&A, with turn-by-turn answers and `done` / `exit` termination.
- [x] Save full questions/answers and a concise model review to local `poc_outputs/`; keep output files ignored by Git.
- [x] Show basic file/input/model errors, checkpoint interview work per turn and provide a fallback summary on failure. No application ingestion exists in this terminal POC.
- [x] Include a fictional sample resume and environment-only credential configuration for non-production use.
- [x] Support an Azure APIM gateway: `POC_WIRE_API` (`chat/completions` or `responses`) and `POC_API_KEY_HEADER` (e.g. `Ocp-Apim-Subscription-Key`); mock-server tested and confirmed live in the trial below.
- [x] Check the internal coding standards and record the subset that applies to a local synthetic POC (local `PRIVATE_NOTES.md`).
- [x] Run a synthetic interview against the APIM gateway (`Junior Python Developer`, `sample_resume.md`, routine model, `responses`); `transcript.json` and `summary.md` generated cleanly under `poc_outputs/` and reviewed.
- [x] Add the Nothing Goes Out rule (`PROGRESS.md`, `AGENTS.md`, README); move internal details to ignored `PRIVATE_NOTES.md`; ignore internal research docs and `docs/`.
- [x] Owner: untracked internal files and replaced the pushed history with one clean commit; only public-safe files are tracked.
- [ ] Confirm with the gateway owner that the pilot key may be used by this local test script.
- [x] Exercise input/error/interruption paths and PDF extraction (moved into v0.2 local checks below).

## v0.2-poc (done, live-verified)

- [x] Breadth before depth: planning call picks `--topics` (default 3) distinct résumé topics; one opening question each plus up to `--follow-ups` (default 1); model may skip with `[[NEXT_TOPIC]]`; fallback to one generic topic.
- [x] Lightweight question templates as built-in styles (opening = concrete situation; follow-up = one detail). No fixed question bank.
- [x] Generic transcript schema `screening-session/0.2` (`job`, `candidate`, `plan.topics[]`, `turns[]` with `topic_id`/`kind`); résumé stored by file name only; review grouped by topic.
- [x] Synthetic data-analyst résumé (`.md` + text-based `.pdf`) and stdlib `test_screening_poc.py` (fake model server): 14 tests pass locally with pinned `pypdf`, and without it.
- [x] Owner: `python -m unittest -v test_screening_poc` passed on the Windows machine.
- [x] Owner: live PDF trial on the gateway (`sample_resume_data_analyst.pdf`): 3 distinct topics, on-topic follow-up, clean `transcript.json` and `summary.md`.

## v0.3-poc (complete; verified)

- [x] `--mode technical` (default, unchanged behaviour), `hr` (non-technical HR screening themes) and `mixed` (both; each topic labelled `technical`/`hr`); question style chosen per topic type; typed fallback topics.
- [x] Guardrails unchanged in every mode (no scoring/ranking/hiring recommendation, no protected-trait, unrelated-personal or salary-history questions, no "culture fit" judgments).
- [x] Transcript schema `screening-session/0.3` with `mode` and topic `type`; `summary.md` starts with `Interview mode:`; README documents modes with a placeholder example.
- [x] Mode tests (all three modes, fallback, invalid mode): 17 tests pass locally with pinned `pypdf` and without it.
- [x] Owner: live-tested `--mode hr`; non-technical topic planning and neutral evidence extraction confirmed.
- [x] Verify updated `summary.md` layout live: ≤220 words in `## Quick takeaway`, `## Evidence by topic` (one bullet per topic with Q numbers), `## Suggested follow-up` (2–3 bullets); `Interview mode:` header and all guardrails kept; layout covered by 18 unit tests.
- [x] Full code review completed and v0.3-poc pushed to GitHub.
- [x] Codex CLI recorded as the active workflow tool.
- [ ] Deferred pending HR feedback: live-test `--mode mixed` (confirm both `technical` and `hr` topics) and keep ERP integration deferred.
- [ ] Adjust wording only if HR feedback identifies a problem.

## Later-V2 / Future Versions

- [ ] Consider a fixed or HR-approved question bank after reviewing v0.2 outputs.
- [ ] Decide whether AI résumé screening belongs before or after the interview, or later; keep it out of V1.
- [ ] Design deeper HR and ERP workflow integration.

## v0.4-poc (local; mock-tested)

- [x] Add a stdlib-only Business Central client with Entra client credentials, HTTPS enforcement for remote hosts, redirect blocking, a 60-second timeout and redacted errors.
- [x] Add opt-in `--bc-app-no`; standalone sessions keep schema/version 0.3, while opted-in sessions use schema/version 0.4 and a session GUID.
- [x] Map completed sessions to `Completed`, interruption to `Skipped`, and model/network/BC failures to `Error`; retain local outputs if sync fails.
- [x] Mock-test lookup, conditional metadata updates, transcript and summary stream upload ordering, status mappings, relative and full same-origin entity/media edit links, normalized OData path spellings, cross-host/credential/query/fragment/path-traversal rejection, error redaction, redirects, missing stream metadata and local-output retention.
- [x] Verify local behavior suite: 36 tests run (35 pass, one optional PDF test skipped); syntax checks pass. Focused regressions cover Ctrl+C status mapping, transient Windows file-replace locks and relative/full OData links.
- [x] Sandbox accepted metadata updates and transcript/summary stream writes for a synthetic application (2026-12-17).
- [x] Read back the stored transcript/summary for the synthetic application: status, mode, session GUID, transcript turns and byte-identical summary match local outputs; no résumé text stored (2026-12-17).
- [x] Document BC sync pitfalls in `BC_INTEGRATION_PITFALLS.md` and keep masked diagnostics in `tools/` (2026-12-17).
- [x] S1 sync hardening (2026-12-17): a single `sync_to_bc()`; the record is closed out as `Error` on Ctrl+C during sync and on file or unexpected errors; Ctrl+C during setup gives `Skipped`; `error_status_written` is recorded; `BC_FIELD_TRANSCRIPT` is optional (unset keeps the transcript local); 43 tests (42 pass, one PDF skip). Mock-only; owner sandbox rerun pending.
- [x] S2 flow edge cases (2026-12-17): zero answers → `Skipped` with no review call; NEXT_TOPIC ignored on openings (one retry, then a generic opening) and detected mid-text; answers capped at 4,000 characters with a notice and `answer_truncated_from`; `Topic X of Y` progress; 11 `test_s2_*` tests; 54 tests (53 pass, one PDF skip). Mock-only.
- [x] S3 (2026-12-17): `--bc-resync <run folder>` (no interview, no model calls, one attempt, recorded status reused, clear bad-folder errors) and the `--bc-overwrite` guard against another session's `Completed` (checked at setup and before the final writes; nothing written when blocked); 13 `test_s3_*` tests; 67 tests (66 pass, one PDF skip). Mock-only; sandbox resync pending.
- [x] S4 part 1 (2026-12-17): BC extension sync timestamp (set server-side on status change) and sync message fields exposed by the API, extension version bump, local AL compile clean, backup taken; `bc_link_check.py` prints property names and types only.
- [x] Owner: published the S4 extension version to the sandbox; `bc_link_check.py` confirmed the new string properties, the DateTimeOffset annotation and the link shapes (2026-12-17).
- [x] S4 part 2 (2026-12-17): optional `BC_FIELD_SYNC_MESSAGE` (redacted note of at most 250 characters on `Error`, cleared on start/`Completed`/`Skipped`, payload unchanged when unset); fake server mirrors the masked sandbox shape; 10 `test_s4_*` tests; 77 tests (76 pass, one PDF skip).
- [x] Owner: live sandbox run with `BC_FIELD_SYNC_MESSAGE` set on the synthetic application; readback showed `Completed`, an empty sync message, and transcript and summary matching local (2026-12-17).
- [x] S5 BC extension (2026-12-17, local compile only): read-only AI Screening part on the requisition page plus a group and actions on the application card, a summary viewer, byte-for-byte download actions, a view permission set and an extension version bump; backup taken; `alc` 0 errors, 0 warnings; one `test_s5_*` test (summary upload equals `summary.md` bytes); 78 tests (77 pass, one PDF skip).
- [x] Owner: published the S5 extension version, assigned the view permission set, every AI Screening action works on the synthetic record, and the downloaded summary's SHA-256 matches `summary.md` (2026-12-17).
- [x] S6 docs only (2026-12-17): `AZURE_BLOB_DESIGN.md` and `COPILOT_MCP_READINESS.md` (placeholders only), linked from the README; one `test_s6_*` doc test; 79 tests (78 pass, one PDF skip).
- [ ] Owner decisions before any build: Azure Blob open questions (retention, redundancy, secret storage, networking) and MCP open questions (licensing and charges, privacy review, summary cap, `TenantId` header).
- [ ] Confirm least-privilege application permissions and the recovery path in the sandbox.
- [ ] Verify assigned API permissions and recovery behavior in that sandbox before any broader use.
- [ ] Keep real candidate data, production use and deployment out of scope until HR, security and environment owners approve the required checks.

## Phase 2 (V1): BC-triggered candidate web interview

- [x] Owner approved the free pilot stack, the abandoned-session status mapping and the interview defaults (2026-12-18).
- [x] P2-S1 local browser interview (2026-12-18): shared resumable step engine, candidate page, SQLite store and hand-made local link; 79 existing tests unchanged (78 pass, one PDF skip), 25 new `test_web_app` tests, and a headless Edge check with the fake model.
- [x] Owner: verified P2-S1 against the real gateway and committed it (2026-12-18).
- [x] P2-S2 invites and completion (2026-12-18): invite and clean-up API with a service key, 7-day expiry, reissue, finish early, abandoned interviews, review, BC sync with retry; 79 existing tests unchanged (78 pass, one PDF skip), 49 web tests. Mock-only for Business Central.
- [ ] Owner: review P2-S2, including synthetic sandbox runs that end as `Completed` and as `Skipped`.
- [ ] P2-S3 free hosting: Render and Neon, synthetic data only.
- [ ] P2-S4 BC trigger: invite action, email, setup page, hourly job queue entry.
- [ ] P2-S5 full UAT and hardening.
- [ ] Owner, before P2-S3: gateway approval for a hosted app; data location outside Canada.
- [ ] Owner, before real candidates: HR, security and privacy approval, candidate notice, opt-out or accommodation contact, retention days and a production host.

## Pre-Release / Hardening

- [ ] Plan production reliability, retries, failure handling and edge-case recovery.
- [ ] Design candidate opt-out and accommodation workflows.
- [ ] Review security, privacy and governance before real-candidate use.

## Version history

| Version | Date | Change |
| --- | --- | --- |
| `v0.1-poc` | 2026-12-07 | Initial lean POC scope; nothing built. |
| `v1.0-dev` | 2026-12-18 | P2-S2: invite and clean-up API, link expiry, reissue, finish early, abandoned interviews, shared review and BC sync with retry. Local suites: 79 existing tests (78 passed, one skipped) and 49 web tests. |
| `v1.0-dev` | 2026-12-18 | P2-S1: shared resumable step engine, candidate web page, SQLite session store and local links. Local suites: 79 existing tests (78 passed, one skipped) and 25 web tests. |
| `v0.1-poc` | 2026-12-07 | Added the minimal Python terminal prototype, synthetic resume, API configuration instructions, optional PDF dependency and ignored per-session transcript/summary output. Syntax validated; behavioral/live endpoint checks pending. |
| `v0.1-poc` | 2026-12-07 | Added Responses API and custom key-header support for an Azure APIM gateway; recorded the applicable internal-standards subset. Mock-server tests passed; live trial pending. |
| `v0.1-poc` | 2026-12-07 | Live synthetic trial completed and reviewed on the APIM gateway's routine model (`responses`); end-to-end flow working. Breadth-vs-depth tuning added to Later-V2; edge-case/PDF testing deferred. No code changes. |
| `v0.1-poc` | 2026-12-07 | Public-safety cleanup: Nothing Goes Out rule, `AGENTS.md`, sanitized tracked docs, internal details moved to ignored `PRIVATE_NOTES.md`, `.gitignore` extended. No code changes. |
| `v0.2-poc` | 2026-12-08 | Topic-planned interview (breadth before depth), question-style templates, transcript schema 0.2, synthetic PDF résumé, stdlib behaviour tests. Local checks pass; live trial pending. |
| `v0.2-poc` | 2026-12-10 | Unit tests passed on Windows; live PDF trial passed (3 topics, on-topic follow-up). Public history replaced by one clean commit. |
| `v0.3-poc` | 2026-12-10 | Added `--mode technical/hr/mixed`, transcript schema 0.3 (`mode`, topic `type`), mode line in summary, mode tests (17 total). Local checks pass; Windows/live trial pending. |
| `v0.3-poc` | 2026-12-10 | `--mode hr` live-tested. Review prompt tightened to ≤220 words in three scannable sections (Quick takeaway, Evidence by topic bullets, Suggested follow-up); guardrails unchanged; review-layout test added (18 tests). `--mode mixed` live test deferred. |
| `v0.3-poc` | 2026-12-14 | Sign-off: HR mode and updated summary layout verified live; layout covered by 18 unit tests; full code review completed; pushed to GitHub. Codex CLI active workflow. Mixed mode and ERP integration deferred pending HR feedback. |
| `v0.4-poc` | 2026-12-16 | Added opt-in, stdlib-only Business Central client and mocked tests; local implementation only. Published metadata, sandbox stream semantics and permissions remain unverified. |
| `v0.4-poc` | 2026-12-16 | Resolve relative OData entity and stream edit links from the service root; reject cross-host and traversal links. Local suite: 30 passed, one optional PDF test skipped. |
| `v0.4-poc` | 2026-12-16 | Cover full same-origin links with normalized OData path spelling, plus credential/query/fragment rejection and missing-media-link fail-closed behavior. Local suite: 33 passed, one optional PDF test skipped; successful sandbox writes remain unverified. |
| `v0.4-poc` | 2026-12-17 | Upload a transcript JSON copy (application number and session GUID, no résumé text or local sync state) to a second configured stream before the summary; new `BC_FIELD_TRANSCRIPT`. BC setup failures now warn before the interview starts. Local suite: 35 passed, one optional PDF test skipped; sandbox writes remain unverified. |
| `v0.4-poc` | 2026-12-17 | S6 (docs only): Azure Blob transcript storage design note and Copilot Studio / BC MCP readiness note; plan v3 complete. Local suite: 78 passed, one optional PDF test skipped. |
| `v0.4-poc` | 2026-12-17 | S5: read-only AI Screening UI in the BC extension (requisition list part, application card group and actions, summary viewer, byte-for-byte downloads, view permission set); local AL compile clean, not published. Local suite: 77 passed, one optional PDF test skipped. |
| `v0.4-poc` | 2026-12-17 | S4 part 2: fake BC mirrors the masked sandbox shape; optional, redacted, 250-character `BC_FIELD_SYNC_MESSAGE`, cleared on success. Local suite: 76 passed, one optional PDF test skipped. |
| `v0.4-poc` | 2026-12-17 | S4 part 1: BC extension sync timestamp and message fields (local AL compile clean, not published); `bc_link_check.py` prints property names and types. Python suite unchanged: 66 passed, one optional PDF test skipped. |
| `v0.4-poc` | 2026-12-17 | S3 rerun guard (`--bc-overwrite`) and `--bc-resync` recovery; stateful fake BC record; README coverage test. Local suite: 66 passed, one optional PDF test skipped. |
| `v0.4-poc` | 2026-12-17 | S2 interview edge cases: zero-answer exit → `Skipped` without a review call, NEXT_TOPIC ignored on openings and detected mid-text, 4,000-character answer cap, `Topic X of Y` progress, README coverage test. Local suite: 53 passed, one optional PDF test skipped. |
| `v0.4-poc` | 2026-12-17 | S1 sync hardening: a single `sync_to_bc()`; Ctrl+C, file and unexpected errors close the BC record out as `Error`; Ctrl+C during setup gives `Skipped`; `error_status_written` recorded; `BC_FIELD_TRANSCRIPT` optional. Local suite: 42 passed, one optional PDF test skipped. |
| `v0.4-poc` | 2026-12-17 | Sandbox lookup showed relative edit links resolve from the OData service root (not the company path) and BLOB streams publish no media ETag. Fixed link resolution, stream writes now `PATCH` with record-ETag fallback; fake server mirrors the real link shapes. Local suite: 35 passed, one optional PDF test skipped; sandbox write still unverified. |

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
