# AI Screening progress

> Purpose: Compact state and handoff for the next session.

## Nothing Goes Out rule (applies to every session and edit)

1. **Never commit, push, paste or publish:** API keys, tokens, passwords, `.env` files, `poc_outputs/`, real candidate data, or internal/proprietary company details (internal gateway URLs and model/deployment names, company standards or docs, internal ERP object IDs/names, customer or tenant details, local user paths).
2. **Internal details live only in local, ignored files:** `PRIVATE_NOTES.md` (gateway values, standards check, ERP pointers) and the research docs listed in `.gitignore`. Tracked files use placeholders such as `https://<your-apim-name>.azure-api.net/openai/v1`.
3. **Before every commit/push:** run `git status`, `git diff --cached --stat` and `git diff --cached`; confirm only intended, public-safe files are staged, and that nothing ignored was force-added. Never use `git add -f` on ignored files.
4. **Keep company work private unless explicitly cleared** by the owner. If anything internal is ever pushed, stop, make the repo private, tell the owner, and clean history before continuing.

## Current phase & version

`POC` · `v0.3-poc` complete and verified · `--mode hr` live-tested; the updated ≤220-word, three-section `summary.md` layout verified live and in 18 unit tests; full code review complete; pushed to GitHub. `--mode mixed` and ERP integration remain deferred pending HR feedback. Codex CLI is the active workflow tool. This is not a production deployment.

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

## Open questions

- Provider: trial gateway/model confirmed working (including `store: false`). Still open: gateway-owner approval for using the pilot key from this script, and the long-term provider/cost choice beyond the POC.
- Future hosting, support and recovery remain open; this POC only checkpoints local interview work, without application ingestion.
- `--mode mixed` live testing and ERP integration remain deferred pending HR feedback; details stay in local-only research docs.

## Done / next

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
- No credentials are stored. Set `POC_API_BASE`, `POC_WIRE_API`, `POC_API_KEY_HEADER`, `POC_MODEL` and `POC_API_KEY` in the terminal process environment only.
- Local files are not encrypted and may be synced by OneDrive. Model output needs human review. Disk/permission failures cannot guarantee saves; long sessions remain subject to the provider's context limits.

## Pointers

- [V1_CHECKLIST.md](V1_CHECKLIST.md): current scope and deferred work.
- [README.md](README.md): PowerShell setup/run commands (placeholders), interview shape, transcript schema, test command, optional PDF install.
- [test_screening_poc.py](test_screening_poc.py): local behaviour checks (no network).
- [AGENTS.md](AGENTS.md): short agent instructions, including the Nothing Goes Out rule.
- Local only (ignored, not in the public repo): `PRIVATE_NOTES.md` (real gateway values, internal standards check, ERP pointers), `docs/standards.md`, and the research docs `architecture.md`, `concepts.md`, `decisions.md`, `flows.md`, `manifest.md`, `onboarding.md`.

## Resume-in-new-chat rule

Read `PROGRESS.md` and `V1_CHECKLIST.md` first, then `PRIVATE_NOTES.md` if it exists locally. Follow the Nothing Goes Out rule. Ask only if blocked; update `PROGRESS.md` when milestones change and keep the checklist/version history current.
