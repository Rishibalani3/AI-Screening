# AI Screening V1 checklist

> Purpose: Keep the initial prototype small and track what moves into later versions.

**Version:** `v0.2-poc` · **Status:** v0.1 flow live-tested; v0.2 topic-planned interview implemented and locally tested, live trial pending · **Volume:** about 10–20 applications per role, up to about 100.

## V1-Now (POC)

Checked items mean implemented in code. Only the live-trial item was validated against the live model.

- [x] Accept a role title and synthetic test résumé file path; UTF-8 text/Markdown plus optional text-based PDF extraction.
- [x] Implement model-led, resume-context job-related terminal Q&A, with turn-by-turn answers and `done` / `exit` termination.
- [x] Save full questions/answers and a concise model review to local `poc_outputs/`; keep output files ignored by Git.
- [x] Show basic file/input/model errors, checkpoint interview work per turn and provide a fallback summary on failure. No application ingestion exists in this terminal POC.
- [x] Include a fictional sample resume and environment-only credential configuration for non-production use.
- [x] Support an Azure APIM gateway: `POC_WIRE_API` (`chat/completions` or `responses`) and `POC_API_KEY_HEADER` (e.g. `Ocp-Apim-Subscription-Key`); mock-server tested and confirmed live in the trial below.
- [x] Check the internal coding standards and record the subset that applies to a local synthetic POC (local `PRIVATE_NOTES.md`).
- [x] Run a synthetic interview against the APIM gateway (`Junior Python Developer`, `sample_resume.md`, routine model, `responses`); `transcript.json` and `summary.md` generated cleanly under `poc_outputs/` and reviewed.
- [x] Add the Nothing Goes Out rule (`PROGRESS.md`, `AGENTS.md`, README); move internal details to ignored `PRIVATE_NOTES.md`; ignore internal research docs and `docs/`.
- [ ] Owner: untrack internal files (`git rm --cached`), verify staged diff, and decide on history cleanup for the two already-pushed commits (they contain internal docs and gateway details; no secrets found).
- [ ] Confirm with the gateway owner that the pilot key may be used by this local test script.
- [x] Exercise input/error/interruption paths and PDF extraction (moved into v0.2 local checks below).

## v0.2-poc (current)

- [x] Breadth before depth: planning call picks `--topics` (default 3) distinct résumé topics; one opening question each plus up to `--follow-ups` (default 1); model may skip with `[[NEXT_TOPIC]]`; fallback to one generic topic.
- [x] Lightweight question templates as built-in styles (opening = concrete situation; follow-up = one detail). No fixed question bank.
- [x] Generic transcript schema `screening-session/0.2` (`job`, `candidate`, `plan.topics[]`, `turns[]` with `topic_id`/`kind`); résumé stored by file name only; review grouped by topic.
- [x] Synthetic data-analyst résumé (`.md` + text-based `.pdf`) and stdlib `test_screening_poc.py` (fake model server): 14 tests pass locally with pinned `pypdf`, and without it.
- [ ] Owner: run `python -m unittest -v test_screening_poc` on the Windows machine.
- [ ] Owner: live-test v0.2 on the gateway with the PDF and Markdown résumés; confirm 2–3 distinct topics and on-topic follow-ups.
- [ ] Adjust defaults or prompt wording only if the live review shows a problem.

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
