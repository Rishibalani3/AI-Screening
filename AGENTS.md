# Agent instructions

> Purpose: Give agents the scope and safety rules for maintaining this local prototype.

- Scope: `v0.4-poc`, a lightweight local terminal prototype (standard library only for the model and optional Business Central clients; optional `pypdf` for PDFs). Business Central sync is opt-in and unverified outside mocks. No over-engineering, frameworks or web UI.
- **Session startup & living docs rule:** Start every session by reading `PROGRESS.md` and `V1_CHECKLIST.md`, then `PRIVATE_NOTES.md` if it exists locally. Whenever design, components, verification status, or decisions change, update all six ignored local research docs (`architecture.md`, `concepts.md`, `decisions.md`, `flows.md`, `manifest.md`, `onboarding.md`) plus `PROGRESS.md` and `V1_CHECKLIST.md` together; every new or edited file must include a concise purpose summary.
- **Nothing Goes Out:** never commit, push, paste or publish keys, tokens, `.env`, `poc_outputs/`, real candidate data, or internal company details (internal URLs, model/deployment names, company standards/docs, ERP object IDs/names, customer/tenant details, local user paths). Keep internal values in ignored `PRIVATE_NOTES.md` and keep the six local research docs ignored; use placeholders in tracked files.
- Before any commit/push, run `git status`, `git diff --cached --stat` and `git diff --cached`; never `git add -f` ignored files. Keep company work private unless the owner explicitly clears it.
- Synthetic data only. Tests: `python -m unittest -v test_screening_poc` (mock servers only; no external network). Syntax check: `python -c "import ast; from pathlib import Path; [ast.parse(Path(name).read_text(encoding='utf-8'), filename=name) for name in ('screening_poc.py', 'bc_client.py')]; print('Syntax OK')"`.
