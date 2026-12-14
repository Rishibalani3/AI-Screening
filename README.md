# Terminal screening POC — v0.3-poc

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
follow-ups when the answer already covers it. Defaults give at most 6 questions.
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

Answer one question at a time. Blank answers are re-prompted. Type `done` or `exit`
to finish early and request a summary.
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
  `topic_id`, `kind`, `question`, `answer`), plus model, wire API and status. Readers of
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

## Scope and validation

Use synthetic data and a non-production endpoint. The model sees the resume and
answers; it is prompted to ask job-related questions and summarize answer evidence
for a human, with no resume scoring, ranking or hiring recommendation. Model
instructions are not a guarantee of content quality; the owner reviews outputs.

No portal, ERP integration, fixed question bank, database, retry service or
production deployment is included. Hosting, provider and support choices remain
open; local files and the configurable API interface are the choices for this POC.

Local checks (standard library, fake model server, no network, synthetic data):

```powershell
python -m unittest -v test_screening_poc
```

They cover the topic plan and follow-up limits, the review layout and its guardrail
wording, all three `--mode` values (topic
types, question styles, guardrail text, summary line, fallback topics) and an invalid
mode, both wire APIs and key headers,
early finish, interruption, file/PDF/configuration errors, redirects and 401s. PDF
checks run only when `pypdf` is installed. Coverage is not measured.

## Nothing Goes Out

Never commit keys, tokens, `.env`, `poc_outputs/`, real candidate data or internal
company details. Check `git status` and `git diff --cached` before every commit.
See `PROGRESS.md` for the full rule.
