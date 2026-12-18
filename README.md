# Terminal screening POC — v0.4-poc

> Purpose: Explain how to run the local screening prototype, including its opt-in, non-production Business Central sync.

A single Python script for a synthetic resume → topic-planned terminal Q&A → local
transcript and concise human review. Python 3.10+; no mandatory third-party packages.

## Run in PowerShell

From the repository folder:

```powershell
# Set your trusted provider's OpenAI-compatible API base and actual model ID.
$env:POC_API_BASE = 'https://api.openai.com/v1'
$env:POC_MODEL = 'YOUR_MODEL_ID'
# Skip this prompt if POC_API_KEY is already set, or if a local server needs no key.
$env:POC_API_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'API key' -AsSecureString)).Password

python .\screening_poc.py --role "Junior Python Developer" --resume ".\test_resumes\sample_resume.md"
```

`YOUR_MODEL_ID` is a placeholder: use a model your endpoint supports. The script
defaults to `https://api.openai.com/v1` if `POC_API_BASE` is absent.

| Variable | Default | Purpose |
| --- | --- | --- |
| `POC_WIRE_API` | `chat/completions` | `chat/completions` sends `messages` and reads `choices[0].message.content`. `responses` sends `input` (with `store: false`) to `<base>/responses` and reads the `output_text` parts of `output`. |
| `POC_API_KEY_HEADER` | `Authorization` | With the default, sends `Authorization: Bearer <key>`. Any other header name (e.g. `Ocp-Apim-Subscription-Key`) sends `<header>: <key>` with no prefix. |

### Example: Azure API Management (APIM) gateway

Replace the placeholders with the values your gateway owner gives you. Keep real
gateway URLs, model names and keys out of tracked files.

```powershell
$env:POC_API_BASE = 'https://<your-apim-name>.azure-api.net/openai/v1'
$env:POC_WIRE_API = 'responses'                      # or chat/completions, per your gateway
$env:POC_API_KEY_HEADER = 'Ocp-Apim-Subscription-Key'
$env:POC_MODEL = '<your-model-id>'
$env:POC_API_KEY = $env:<YOUR_GATEWAY_KEY_VARIABLE>   # or use the Read-Host prompt above
```

Use a gateway and key you are authorized to use for this kind of test, and
prefer the lowest-cost model the gateway offers.

For a local OpenAI-compatible server, set its base (for example
`http://localhost:8000/v1`) and the actual model it serves. HTTP is permitted only
for localhost/loopback; remote endpoints require HTTPS and an API key. Point this
only at an endpoint you trust. Credentials remain in your process environment;
do not put them in files, command arguments, transcripts or chat.

### Interview shape (breadth before depth)

First, one planning call picks up to `--topics` distinct role-relevant topics from the
resume (default 3), each with its resume evidence. The script then asks one opening
question per topic (a concrete situation: what, how, result) and up to `--follow-ups`
follow-ups (default 1) that probe one detail. The model may skip a topic's remaining
follow-ups when the answer already covers it (the `[[NEXT_TOPIC]]` marker anywhere in
a follow-up reply). Every topic still gets its opening question: a marker in an
opening reply is removed. If nothing is left, the script asks the model once more,
then falls back to a generic opening question. Defaults give at most 6 questions.
If the plan is unusable, the script continues with generic topics.

### Interview modes (`--mode`)

| Mode | Topics planned | Question style |
| --- | --- | --- |
| `technical` (default) | Hands-on skills, projects and responsibilities from the resume | Concrete situation (what, how, result); follow-ups probe a trade-off, debugging step, decision or outcome |
| `hr` | Non-technical HR screening: motivation for the role, work style, collaboration, communication, ownership, practical role expectations | Behavioural, non-technical; follow-ups probe the candidate's own actions, reasoning, teamwork or learning |
| `mixed` | Both; each topic is labelled `technical` or `hr` | Per topic, using that type's style |

Every mode keeps the same guardrails: no scoring, ranking or hiring recommendation,
no questions about protected traits, unrelated personal life or salary history, and
no "culture fit" judgments in the review.

```powershell
# Placeholder example: replace the role and resume with your own synthetic test data.
python .\screening_poc.py --role "<Role title>" --resume ".\test_resumes\<synthetic_resume>.md" --mode hr --topics 3 --follow-ups 1
```

Answer one question at a time. Each question shows its progress, for example
`Q4 (Topic 2 of 3: <topic>, follow-up)` (Topic X of Y). Blank answers are re-prompted.
Answers longer than 4,000 characters are cut to the first 4,000 characters, with a
notice; the turn records the original length in `answer_truncated_from`. Type `done`
or `exit` to finish early and request a summary. If you finish with no answers
recorded, no review model call is made, `summary.md` explains that there was no
review, and a Business Central run maps it to `Skipped`.
Ctrl+C or end-of-input saves recorded progress with a fallback summary, without
another model request. Answers are single-line in this lightweight POC.

## Resume formats and outputs

- UTF-8 `.txt`, `.md`, `.markdown` work without installing packages.
- Optional text-based PDF support: `python -m pip install -r requirements-pdf.txt`.
  Encrypted, scanned/image-only PDFs and OCR are unsupported; export to text instead.
- Each session writes `poc_outputs/<UTC timestamp>_<id>/transcript.json` and
  `summary.md`, relative to the script directory. `transcript.json` (schema
  `screening-session/0.3`) holds `mode`, `job.title`, `candidate.resume_file` (file
  name only) and `candidate.resume_text`, `plan.topics[]` (`id`, `name`, `type`
  = `technical`/`hr`, `resume_evidence`, `why_relevant`), and `turns[]` (`number`,
  `topic_id`, `kind`, `question`, `answer`, and `answer_truncated_from` only when an
  answer was cut), plus model, wire API and status. Readers of
  older `0.2` transcripts can treat a missing `mode`/`type` as `technical`. A last
  unanswered question remains in the transcript. `summary.md` starts with
  `Interview mode: <mode>`, then a model review of at most 220 words in three
  sections: `## Quick takeaway` (1–2 neutral sentences), `## Evidence by topic` (one
  bullet per topic with question numbers: what the answers showed vs. what stayed
  unaddressed or resume-only) and `## Suggested follow-up` (2–3 bullets for a human
  interviewer). If the review call fails, a short fallback summary is saved instead.
- Transcripts are checkpointed before displaying questions and after each answer.
  Model failures stop the session with a clear error and preserve recorded turns.
  If a review fails, `summary.md` contains counts/status and asks for manual review.
  File-write failures are reported; disk/permission failures cannot guarantee saves.
- Resume limit: 2 MB and 60,000 extracted characters. Requests time out after
  60 seconds. Provider context limits still apply as an interview grows.
- `poc_outputs/` is ignored by Git. It is ordinary local storage, not encrypted.
  A cloud-synced folder (such as OneDrive) may copy it; never commit it.

## Optional Business Central sync (v0.4-poc)

Standalone runs keep the `screening-session/0.3` transcript schema. Add
`--bc-app-no` to opt into a Business Central lookup and sync; that run uses
`screening-session/0.4` and adds a session GUID. The adapter uses Entra
client-credentials authentication, updates status and metadata, then uploads
the transcript JSON (with the application number, but without résumé text or
local sync state) when `BC_FIELD_TRANSCRIPT` is set, and the local `summary.md` bytes to that application record. Use synthetic candidate data and an approved
non-production environment only.

Set the integration configuration in the current PowerShell process. These
examples contain placeholders only; the API route and JSON property names must
match the API published in the target environment.

```powershell
$env:BC_TENANT_ID = '<tenant-guid>'
$env:BC_CLIENT_ID = '<application-client-id>'
$env:BC_CLIENT_SECRET = '<secret-from-approved-secret-store>'
$env:BC_ENVIRONMENT = '<sandbox-name>'
$env:BC_COMPANY_ID = '<company-guid>'
$env:BC_API_ROUTE = 'api/<publisher>/<group>/<version>/companies({company_id})/<entity-set>'
$env:BC_FIELD_APP_NO = '<application-key-json-property>'
$env:BC_FIELD_STATUS = '<status-json-property>'
$env:BC_FIELD_MODE = '<mode-json-property>'
$env:BC_FIELD_SESSION_ID = '<session-guid-json-property>'
$env:BC_FIELD_SUMMARY = '<summary-stream-json-property>'
$env:BC_FIELD_TRANSCRIPT = '<transcript-stream-json-property>'   # optional; unset keeps the transcript local
$env:BC_FIELD_SYNC_MESSAGE = '<sync-message-json-property>'      # optional; unset sends no sync message

python .\screening_poc.py --role "<Role title>" --resume ".\test_resumes\<synthetic_resume>.md" --bc-app-no "<application-number>"
```

The API base and Entra token base default to the official service hosts. Optional
`BC_API_BASE` and `BC_TOKEN_BASE` overrides exist for controlled tests; remote
hosts must use HTTPS (HTTP is accepted only for loopback tests). The client uses
60-second request timeouts, blocks redirects, redacts response bodies, and uses
`If-Match` for entity updates and stream uploads. Stream uploads use `PATCH` on
the published media edit link, with the stream ETag or, when none is published,
the record ETag. Relative OData edit links are resolved from the OData service
root (the route before `companies({company_id})`); absolute links must stay on the configured API
origin and configured collection. Equivalent OData path spellings (encoded
parentheses and company GUID letter case) are normalized for that check; links
with credentials, query/fragment components or path traversal are rejected.
Missing media edit metadata stops the upload. These write details still require
verification against published metadata and an approved sandbox before relying
on the adapter.

`done`/`exit` or normal completion with a saved summary maps to `Completed`;
`done`/`exit` with no answers recorded maps to `Skipped` (no review call);
Ctrl+C/EOF maps to `Skipped`; model, file and BC errors map to `Error`. BC errors leave
the local transcript and summary available and return a failure exit code.
If the final sync fails or is interrupted with Ctrl+C, the script tries once to
set the record to `Error` (press Ctrl+C again to skip that), so a record is not
left `In Progress`. `transcript.json` then records `bc_sync` with the redacted
message, `attempted_status`, `transcript` (`uploaded`, `local_only` or
`not_sent`) and `error_status_written`. When `BC_FIELD_TRANSCRIPT` is unset, a
notice prints before the interview, and only the summary and status are sent.
Standalone runs do not contact Business Central.

Optional sync message: when `BC_FIELD_SYNC_MESSAGE` names the extension's text
property, every status update also sends a short note. It is cleared (`""`) when
the run starts and on `Completed` or `Skipped`. On `Error`, it holds the reason:
a redacted sync failure (`Sync failed: ...`) or the local cause (`Model error: ...`,
a failed review, or a file error). Notes are one line and at most 250 characters.
Secrets, bearer tokens, URLs and GUIDs are masked again before sending, and no
stack traces are sent. When the variable is unset, the update payload is unchanged.
The extension's sync timestamp is read-only: Business Central sets it when the
screening status changes, and the client never writes it.

Viewing results in Business Central: the owner's sandbox extension (kept outside
this repository) adds a read-only AI Screening list to the requisition page and an
AI Screening section to the application card. Both show the screening status, mode,
sync time, sync message and whether a summary and transcript are stored, with
actions to view the summary and download it (`.md`) or the transcript (`.json`).
Downloads return the stored bytes unchanged: the summary matches the run's
`summary.md` byte for byte. The transcript is the copy taken at upload time (no
`bc_sync` block, no résumé text), so it differs from the final local
`transcript.json`.

### Rerun guard and resync (`--bc-overwrite`, `--bc-resync`)

Before the interview, the script refuses to start (exit code 1, no model calls,
nothing written) when the record already shows `Completed` for another
screening session, or for an unknown one. It checks again just before the final
sync and writes nothing if another session has completed the record in the
meantime. Records at `Not Started`, `In Progress`, `Skipped` or `Error`, and a
record completed by the same session, are not blocked. To replace an earlier
`Completed` screening on purpose, add `--bc-overwrite`:

```powershell
python .\screening_poc.py --role "<Role title>" --resume ".\test_resumes\<synthetic_resume>.md" --bc-app-no "<application-number>" --bc-overwrite
```

If a sync failed (for example a network error or HTTP 412), push the saved run
again without repeating the interview:

```powershell
python .\screening_poc.py --bc-resync ".\poc_outputs\<run folder>"
```

`--bc-resync` makes no model calls (the `POC_*` variables are not needed) and
no blind retries: it is one attempt per command. It reads the application
number, session GUID and status from the folder's `transcript.json`. It reuses
the Business Central status the run decided on, or derives it from the saved
session. Then it uploads the transcript (only when `BC_FIELD_TRANSCRIPT` is set)
and the existing `summary.md`, and sets that status. It does not set
`In Progress` first. The run's `transcript.json` is updated with `bc_sync`, where
`source` is `resync`. The same `Completed for another` session guard applies;
add `--bc-overwrite` to override it. A missing folder, a missing or invalid
`transcript.json`, a standalone (non-`--bc-app-no`) run, a run blocked before
its interview, or a missing `summary.md` stops with a clear error and contacts
nothing. `--bc-resync` cannot be combined with `--role`, `--resume` or
`--bc-app-no`.

## Candidate web interview (Phase 2, local only)

> Status: slices P2-S1 and P2-S2. Runs on this computer with synthetic data. Hosting, and
> the invite button and email in Business Central, are later slices.

The candidate opens a link, clicks **Start interview** and answers one question at a
time in the browser. The web app uses the same step engine, prompts and rules as the
terminal script, with 3 topics and 1 follow-up each.

```powershell
python -m pip install -r requirements-web.txt

# Window 1: set the POC_* variables as for the terminal script, then start the server.
python .\web_app.py serve

# Window 2: create a link (add --mode hr or --mode mixed if needed) and open it in a browser.
python .\web_app.py link --role "Junior Python Developer" --resume ".\test_resumes\sample_resume.md"
```

- **Link:** the token comes after `#`, so it is not sent in the URL or written to server
  logs. Only its SHA-256 hash is stored, so a lost link cannot be shown again. Opening
  the link changes nothing until Start is clicked.
- **Saving:** each answer is saved before the model is called. The candidate can refresh,
  close the page or come back after a server restart, and continues at the same question.
- **Double clicks and second tabs:** the first answer to a question stands, and only one
  request at a time calls the model for a session. If the server stops during a model
  call, the session continues after at most 4 minutes.
- **Answers:** the 4,000-character cap applies, with a live counter and a notice. `done`
  and `exit` are ordinary answers here; they are commands only in the terminal.
- **Model errors:** the candidate sees a short message and a Try again button. Details go
  to the server log only.
- **Expiry:** links last 7 days (`--valid-minutes` changes this for a test). The candidate
  can come back until then. After that, no more answers are accepted.
- **Storage:** a SQLite file in `%LOCALAPPDATA%\ai-screening\`, outside the repository.
  Set `WEB_DB_PATH` to use another file. It is not encrypted; delete it to remove all
  local sessions, including the synthetic résumés in them.
- The server accepts connections from this computer only and uses Flask's development
  server. Do not expose it to a network.

### Endings and Business Central sync

Add `--bc-app-no "<application-number>"` to the `link` command, and set the `BC_*`
variables from the sync section above in the server's window. The record is set to
`In Progress` when the candidate clicks Start, not when the link is made or opened.

| Ending | Review | Business Central status |
| --- | --- | --- |
| All questions answered | Yes | `Completed` |
| **Finish early** clicked, with answers | Yes | `Completed` (same as `done` in the terminal) |
| **Finish early** clicked, no answers | No | `Skipped` |
| Link expired after Start, with answers | Yes, with a line saying it was not finished | `Skipped` |
| Link expired after Start, no answers | No | `Skipped` |
| Never started | No | Unchanged (`Not Started`) |

- The finished page starts the review and sync, which continue if the candidate closes it.
  The candidate never sees their outcome.
- If the review or sync fails, the record shows `Error` with a note when it can be reached.
  The clean-up run tries again, at most 24 times and at least 10 minutes apart. A finished
  review is kept, so a retry does not pay for it again.
- The clean-up run also closes expired interviews. It will be called hourly by Business
  Central; until then, run it by hand with the `POC_*` and `BC_*` variables set:

```powershell
python .\web_app.py sweep
```

- The rerun guard is unchanged. If the record is already `Completed` for another session,
  the candidate sees that the link is no longer active, and nothing is written. Add
  `--bc-overwrite` to the `link` command to replace it.
- One application has one working link. A new link cancels the earlier one; if that
  interview was started or finished, `--bc-overwrite` is required and its unsynced answers
  are not sent.

### Calls from Business Central

Set `WEB_SERVICE_KEY` (at least 32 random characters) in the server's window to turn on two
calls. Both need `Authorization: Bearer <service key>`. Never commit this key. Set
`WEB_PUBLIC_URL` to the site's https address once it is hosted; links are built from it.

| Call | Purpose |
| --- | --- |
| `POST /api/invites` | JSON with `application_no`, `role`, `mode`, `resume_base64` (a text-based PDF up to 2 MB) and optional `overwrite`. Returns `link` and `expires_at`. Returns 409 `interview_exists` if a started or finished interview would be replaced without `overwrite`. |
| `POST /api/sweep` | The clean-up run. Returns counts only. |

## Later design notes (not built)

- [AZURE_BLOB_DESIGN.md](AZURE_BLOB_DESIGN.md): moving transcripts to Azure Blob
  Storage, with Microsoft Entra ID auth, no SAS tokens or account keys, a BC
  reference field (path and SHA-256 hash), and retention.
- [COPILOT_MCP_READINESS.md](COPILOT_MCP_READINESS.md): what a read-only
  Copilot Studio agent would need to read screening summaries through the
  Business Central MCP server, the current gaps, and a sandbox test plan.

## Scope and validation

Use synthetic data and a non-production endpoint. The model sees the resume and
answers; it is prompted to ask job-related questions and summarize answer evidence
for a human, with no resume scoring, ranking or hiring recommendation. Model
instructions are not a guarantee of content quality; the owner reviews outputs.

No production ERP integration, fixed question bank, retry service or production
deployment is included. The candidate web interview is local only. The optional Business Central
adapter is a non-production experiment only; published metadata, sandbox stream
behavior, permissions and recovery remain unverified.

Local checks (standard library, fake model server, no network, synthetic data):

```powershell
python -m unittest -v test_screening_poc
python -m unittest -v test_web_app      # needs requirements-web.txt
```

The web tests cover token hashing, refresh, restart, double submit, the answer cap,
`[[NEXT_TOPIC]]`, model errors, crash recovery, and that the web and terminal interviews send
identical model requests and produce the same summary. With the fake Business Central they
also cover invites, the service key, reissue, expiry, every ending in the table above, the
rerun guard, sync and review retries, and a server stopped in the middle of a sync. The terminal tests are described next.

They cover the topic plan and follow-up limits, the zero-answer exit, `[[NEXT_TOPIC]]`
handling on openings and mid-text, the 4,000-character answer cap, `Topic X of Y`
progress, the review layout and its guardrail
wording, all three `--mode` values (topic types, question styles, guardrail text,
summary line, fallback topics) and an invalid mode, both wire APIs and key headers,
early finish, interruption, file/PDF/configuration errors, redirects and 401s.
Fake BC server cases cover lookup, conditional metadata updates, transcript and
summary stream uploads, the optional transcript field, status mapping (including Ctrl+C → `Skipped`),
Ctrl+C or file errors during sync and setup, a partial-sync conflict, the rerun guard and
`--bc-overwrite`, `--bc-resync` (no model calls, bad run folders), the optional sync message
(set, unset, cleared, capped and redacted), a lookup shaped like the masked sandbox response, byte-identical summary uploads, missing media metadata,
redirects, redacted errors and local-output preservation. These mocks do not
verify actual Business Central behavior. PDF checks run only when `pypdf` is
installed. Coverage is not measured.

## Nothing Goes Out

Never commit keys, tokens, `.env`, `poc_outputs/`, real candidate data or internal
company details. Check `git status` and `git diff --cached` before every commit.
See `PROGRESS.md` for the full rule.
