# AI Screening V1 checklist

> Purpose: Keep the initial prototype small and track what moves into later versions.

**Version:** `v0.3-poc` · **Status:** Complete and verified; `--mode hr` and updated summary layout live-verified, layout covered by 18 unit tests, full code review complete, and pushed to GitHub. `--mode mixed` and ERP integration deferred pending HR feedback. **Active workflow tool:** Codex CLI · **Volume:** about 10–20 applications per role, up to about 100.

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

## Pre-Release / Hardening

- [ ] Plan production reliability, retries, failure handling and edge-case recovery.
- [ ] Design candidate opt-out and accommodation workflows.
- [ ] Review security, privacy and governance before real-candidate use.

## Version history

| Version | Date | Change |
| --- | --- | --- |
| `v0.1-poc` | 2026-12-07 | Initial lean POC scope; nothing built. |
| `v0.1-poc` | 2026-12-07 | Added the minimal Python terminal prototype, synthetic resume, API configuration instructions, optional PDF dependency and ignored per-session transcript/summary output. Syntax validated; behavioral/live endpoint checks pending. |
| `v0.1-poc` | 2026-12-07 | Added Responses API and custom key-header support for an Azure APIM gateway; recorded the applicable internal-standards subset. Mock-server tests passed; live trial pending. |
| `v0.1-poc` | 2026-12-07 | Live synthetic trial completed and reviewed on the APIM gateway's routine model (`responses`); end-to-end flow working. Breadth-vs-depth tuning added to Later-V2; edge-case/PDF testing deferred. No code changes. |
| `v0.1-poc` | 2026-12-07 | Public-safety cleanup: Nothing Goes Out rule, `AGENTS.md`, sanitized tracked docs, internal details moved to ignored `PRIVATE_NOTES.md`, `.gitignore` extended. No code changes. |
| `v0.2-poc` | 2026-12-08 | Topic-planned interview (breadth before depth), question-style templates, transcript schema 0.2, synthetic PDF résumé, stdlib behaviour tests. Local checks pass; live trial pending. |
| `v0.2-poc` | 2026-12-10 | Unit tests passed on Windows; live PDF trial passed (3 topics, on-topic follow-up). Public history replaced by one clean commit. |
| `v0.3-poc` | 2026-12-10 | Added `--mode technical/hr/mixed`, transcript schema 0.3 (`mode`, topic `type`), mode line in summary, mode tests (17 total). Local checks pass; Windows/live trial pending. |
| `v0.3-poc` | 2026-12-10 | `--mode hr` live-tested. Review prompt tightened to ≤220 words in three scannable sections (Quick takeaway, Evidence by topic bullets, Suggested follow-up); guardrails unchanged; review-layout test added (18 tests). `--mode mixed` live test deferred. |
| `v0.3-poc` | 2026-12-14 | Sign-off: HR mode and updated summary layout verified live; layout covered by 18 unit tests; full code review completed; pushed to GitHub. Codex CLI active workflow. Mixed mode and ERP integration deferred pending HR feedback. |
