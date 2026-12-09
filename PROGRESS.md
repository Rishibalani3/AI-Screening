# AI Screening progress

> Purpose: Compact state and handoff for the next session.

## Nothing Goes Out rule (applies to every session and edit)

1. **Never commit, push, paste or publish:** API keys, tokens, passwords, `.env` files, `poc_outputs/`, real candidate data, or internal/proprietary company details (internal gateway URLs and model/deployment names, company standards or docs, internal ERP object IDs/names, customer or tenant details, local user paths).
2. **Internal details live only in local, ignored files:** `PRIVATE_NOTES.md` (gateway values, standards check, ERP pointers) and the research docs listed in `.gitignore`. Tracked files use placeholders such as `https://<your-apim-name>.azure-api.net/openai/v1`.
3. **Before every commit/push:** run `git status`, `git diff --cached --stat` and `git diff --cached`; confirm only intended, public-safe files are staged, and that nothing ignored was force-added. Never use `git add -f` on ignored files.
4. **Keep company work private unless explicitly cleared** by the owner. If anything internal is ever pushed, stop, make the repo private, tell the owner, and clean history before continuing.

## Current phase & version

`POC` · `v0.2-poc` · Topic-planned interview (breadth before depth) implemented and locally tested; live trial of v0.2 pending. `v0.1-poc` end-to-end flow was live-tested on a company Azure APIM gateway. This is not a production deployment.

## Confirmed decisions

- Expect about 10–20 applications per role, up to about 100.
- Upload a test résumé, let the LLM lead the Q&A, and capture the transcript and summary for the owner's review.
- HR focuses on candidate experience, coordination, later evaluation and closing.
- Defer fixed questions, AI résumé screening and deeper HR integration. Keep only basic error handling and no lost applications for V1; see [V1_CHECKLIST.md](V1_CHECKLIST.md).
- Use synthetic data and non-production environments. No automated hiring decision.
- POC implementation: Python standard library, a configurable OpenAI-compatible endpoint (`POC_WIRE_API` = `chat/completions` default or `responses`; `POC_API_KEY_HEADER` default `Authorization: Bearer`), and local files in ignored `poc_outputs/`. Optional text-based PDF extraction uses pinned `pypdf`; text/Markdown needs no packages.
- Trial target: a company Azure APIM gateway using the `responses` wire API, the `Ocp-Apim-Subscription-Key` header and the gateway's routine (lowest-cost) model. Exact values are in local `PRIVATE_NOTES.md`.
- The résumé supplies context for dynamic questions, not a résumé score. The review summarizes answer evidence for the owner.
- v0.2 interview shape: one planning call picks `--topics` (default 3) distinct role-relevant résumé topics; the script asks one opening question per topic plus up to `--follow-ups` (default 1) follow-ups; the model may answer `[[NEXT_TOPIC]]` to skip remaining follow-ups. Unusable plan → one generic topic. "Templates" are built-in question styles (opening = concrete situation/what/how/result; follow-up = one detail), not a fixed question bank.
- Transcript schema `screening-session/0.2`: generic `job`, `candidate` (file name only, no local path), `plan.topics[]`, `turns[]` with `topic_id`/`kind`. Any mapping to internal ERP objects lives only in local `PRIVATE_NOTES.md`.

## Open questions

- Provider: trial gateway/model confirmed working (including `store: false`). Still open: gateway-owner approval for using the pilot key from this script, and the long-term provider/cost choice beyond the POC.
- Future hosting, support and recovery remain open; this POC only checkpoints local interview work, without application ingestion.
- ERP/portal integration is future work; details stay in local-only research docs.

## Done / next

- **Done:** Added `screening_poc.py`, `README.md`, a fictional `test_resumes/sample_resume.md`, optional `requirements-pdf.txt`, and `.gitignore`. The terminal loop accepts a role/file, handles blank answers and `done`/`exit`, and checkpoints questions/answers to `transcript.json` with a `summary.md` review or explicit fallback. Model/network, file and interruption errors print clear messages.
- **Done (gateway support):** Added `POC_WIRE_API` (Responses API via stdlib `urllib`) and `POC_API_KEY_HEADER` (raw-key custom header, validated header name, single-line key). HTTPS-for-remote, redirect blocking, no-secret logging and synthetic-only use unchanged. Internal coding standards checked; applicable subset recorded in `PRIVATE_NOTES.md`.
- **Done (live trial, 2026-12-07):** Ran `Junior Python Developer` with `test_resumes/sample_resume.md` on the gateway's routine model via the APIM `responses` endpoint. `transcript.json` and `summary.md` were generated cleanly under `poc_outputs/` and reviewed by the owner. **`v0.1-poc` now has a working, tested end-to-end terminal flow.**
- **Done (public-safety cleanup, 2026-12-07):** Added the Nothing Goes Out rule (here and in `AGENTS.md`). Removed internal gateway, model, ERP and path details from tracked files into ignored `PRIVATE_NOTES.md`. Listed internal research docs and `docs/` in `.gitignore`. Scan of both pushed commits found no keys, tokens or real candidate data, but they do contain internal docs and gateway details; owner must untrack them and decide on history cleanup (see V1 checklist).
- **Done (v0.2-poc, 2026-12-08, local only):** Topic plan + per-topic follow-up limits (`--topics`, `--follow-ups`), question-style templates, `[[NEXT_TOPIC]]` skip, topic-grouped review, transcript schema 0.2. Added synthetic `test_resumes/sample_resume_data_analyst.md` and a text-based `.pdf` rendering of it. Added `test_screening_poc.py` (stdlib `unittest`, fake model server, runs a temp copy of the script so no repo outputs).
- **Next:** (1) Owner live-tests v0.2 on the gateway with the data-analyst PDF and the original Markdown résumé (commands in `PRIVATE_NOTES.md`); review that 2–3 distinct topics were covered and follow-ups stayed on topic. (2) Tune defaults/prompt wording only if the review shows a problem. (3) Owner still needs to make the Nothing Goes Out cleanup commit (untrack internal files) if not done. Still deferred: HR-approved fixed question bank, AI résumé screening, ERP integration.

## Validation and limits

- Verified runtime: `python --version` → Python 3.12.10.
- Verified syntax command: `python -c "import ast; from pathlib import Path; p = Path('screening_poc.py'); ast.parse(p.read_text(encoding='utf-8'), filename=str(p)); print('Syntax OK: screening_poc.py')"` → `Syntax OK: screening_poc.py`.
- v0.2 local checks: `python -m unittest -v test_screening_poc` → 14 tests OK on Python 3.12 and 3.13 with pinned `pypdf==5.1.0` (1 skipped: the no-pypdf case), also OK without `pypdf` (2 PDF tests skipped) and with a newer `pypdf`. Covers topic plan/dedupe/limit, opening + follow-up pattern, `[[NEXT_TOPIC]]` skip, fallback plan, `--topics`/`--follow-ups` limits, `done`, end-of-input, both wire APIs and key headers, `store: false`, missing/empty/oversized/unsupported files, text/blank/encrypted PDFs, config errors, 307 redirect blocked, 401 without provider body, key never printed. Not yet run on the owner's Windows machine; v0.2 not yet live-tested. Coverage not measured.
- v0.1 live gateway: one synthetic interview completed and owner-reviewed.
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
