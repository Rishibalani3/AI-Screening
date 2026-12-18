# Free Business Central Screening Architecture

Adopt **Cloudflare Pages + Workers/Pages Functions + D1 as the Phase 2 prototype architecture**, while keeping the proposal conditional on provider feasibility and approvals. Pages serves a static browser client, Workers provide authenticated application and candidate APIs, D1 holds short-lived invite-session state and checkpoints, and the existing LLM gateway remains an explicitly external dependency. Server-side Workers call Business Central with Entra client credentials; the browser never receives BC credentials or proprietary provider configuration. This is a **small-prototype recommendation, not an approval** for live candidates or real data. The repository's progress and checklist already contained local edits and were not altered.

## Why this stack fits the P2 constraint

The proposed shape is a better free-tier fit than a conventional VM or Python application host: static asset delivery is not counted against the dynamic Worker quota, while the small prototype can use indexed D1 queries and short-lived records. Cloudflare documents **100,000 dynamic requests/day across Workers Free**, **10 ms CPU per HTTP or Cron invocation**, 128 MB memory and 50 subrequests per invocation; static Pages assets do not count against the dynamic limit ([Workers limits](https://developers.cloudflare.com/workers/platform/limits/), [Workers pricing](https://developers.cloudflare.com/workers/platform/pricing/), [Pages Functions pricing](https://developers.cloudflare.com/pages/functions/pricing/)). D1 adds **5 million reads/day, 100,000 writes/day, 5 GB account storage, 500 MB per database and seven-day Time Travel** on Free ([D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/), [D1 limits](https://developers.cloudflare.com/d1/platform/limits/)). Workers are isolates rather than idle VMs, but Cloudflare gives no uptime/SLA or cold-start guarantee and 10 ms is CPU—not total wall-clock—time.

Cloudflare's official pages establish the Free plan and limits but **do not establish cardless signup** in the materials reviewed. Official Neon documentation does establish permanent/no-card status, but Neon is only a PostgreSQL database, not a complete hosting architecture; use it only if a conventional Python/Postgres backend becomes a hard requirement. Neon Free has five-minute compute suspension and only a six-hour PITR history window ([Neon pricing](https://neon.com/pricing), [history window](https://neon.com/docs/postgres/backup-restore/history-window)). PythonAnywhere offers $0/month hosting but limited free CPU/disk, outbound allowlisting and app-expiry constraints; Render gives visible cold starts, a 750-hour monthly pool and ephemeral storage. Neither is an assumed free-candidate-platform substitute ([PythonAnywhere free features](https://help.pythonanywhere.com/pages/FreeAccountsFeatures/), [Render free services](https://render.com/docs/free)).

**Runtime decision:** the current engine and BC adapter are CPython standard-library code, but Workers' Python runtime is constrained to pure Python/PyEmscripten/Pyodide package support and is still described as early-stage. The lower-risk P2 implementation is a **TypeScript Worker port** with contract-parity tests preserving prompts, answer caps, marker rules, output schema, status mappings and sync ordering. A separate provider-free feasibility spike must decide whether preserving CPython is hard enough to justify PythonAnywhere or another conventional host instead.

## End-to-end invite and interview flow

The BC application-card action should validate the application and create or reuse one immutable session identifier. It should send a bounded HTTPS POST to the Worker, with an idempotency key derived from that identifier and only approved application/reference fields. Do not mark the screening `In Progress` merely because an invite was sent; keep invitation/outbox status separate and set screening `In Progress` when the candidate actually starts. BC SaaS outbound calls require the extension setting **Allow HttpClient Requests** to be enabled; non-HTTPS, cross-origin redirects and unsafe URLs should be rejected ([Call external services with the HttpClient data type](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-httpclient)). The invite API should require authenticated machine-to-machine input and return a stored idempotent result.

The Worker creates an opaque invite URL containing a random unguessable token, stores only a SHA-256 or other approved keyed hash of that token, stores expiry and candidate-session state in D1, and sends no raw token to logs or BC. Prefer placing the token in the URL fragment so it is not sent in the initial HTTP request or ordinary access logs; the first-party client can exchange it for a session. A D1 record can hold role and approved context, the planned topics, each turn's checkpoint, the exact rules state, and a terminal/finalization state. The candidate browser calls only candidate endpoints: start/resume, fetch the next question, submit one answer and request finalization. The Worker validates the token hash, expiry, state and content size on every call; answer submission is idempotent against a turn identifier. The browser stores no credentials or transcript as the system of record.

On completion or explicit closure, a finalization operation is idempotent and durable. It creates the existing structured summary or fallback summary and transcript, then invokes the existing BC sync contract: transcript stream first, summary stream second, and terminal metadata only after stream success. This preserves rerun protection and ETag-based writes. The callback or finalizer uses Entra client credentials and a dedicated least-privilege BC application account; never issue delegated user credentials or Basic access keys. Custom API pages should use an immutable key, narrow update fields and `If-Match`, and should verify readback ([Using Service to Service Authentication](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/administration/automation-apis-using-s2s-authentication), [Developing a custom API](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-develop-custom-api)).

Email remains in BC's existing email capability rather than being sent by the interview service. After the Worker acknowledges a new invite, BC should compose and send the candidate-facing message through its configured email scenario/account. SMTP may be required for service-to-service execution; M365/Current-User connectors do not authenticate under the S2S scenario documented for bound APIs ([Set up email in Business Central](https://learn.microsoft.com/en-us/dynamics365/business-central/admin-how-setup-email)). BC may store only send attempt/outcome and the session reference. Dynamic-link construction through the existing email setup is **not yet verified**, so P2-S2 must prove or falsify it before it is assumed.

The existing local BC API contract is update-only metadata plus summary/transcript streams and has no role/resume context. P2 therefore requires a deliberately reviewed contract extension for the minimum approved role/application context. It must not transmit résumé text unless the privacy/security decision explicitly permits it. The S5 UI remains read-only and requires no candidate invite action.

## Free-tier limits and operating trade-offs

The 100,000 dynamic-request ceiling and D1 read/write limits are adequate for 10–20 applications per role and roughly 100 applications only if quota-use estimates and retries are measured. D1 has a 2 MB row/2 MB string or BLOB ceiling, serial per-database processing and a 30-second SQL limit, so transcripts should be normalized or stored as separate bounded content rather than as a single oversized row ([D1 limits](https://developers.cloudflare.com/d1/platform/limits/)). Worker network waits are not CPU, but LLM and BC calls may exceed subrequest and duration constraints; a Worker should enqueue or return an accepted state where work must continue. A Cron Trigger can expire/finalize a few records, but Free has up to five triggers/account and 10 ms CPU per Cron invocation ([Cron Triggers](https://developers.cloudflare.com/workers/configuration/cron-triggers/)).

Microsoft-documented BC controls include a 350 MB OData request body, 8-minute operation timeout, 429 throttling, 408/504 timeout responses, 150 MiB outbound HttpClient response limit and 65-second upload timeout. For this low-volume design use bounded retries, `Retry-After` handling, ETags and readback rather than assumed exactly-once delivery ([Working with API Limits](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/api-reference/v2.0/dynamics-rate-limits)).

The material weaknesses are **not solved by the free tier**: no independent backup replaces D1 Time Travel, D1 is not a compliance archive, cron CPU is very constrained, and account/free-plan terms can change. Monitor dynamic requests, D1 reads/writes/storage, Cron completion, invite issuance, LLM failures and BC sync outcomes. Candidate and transcript export, purge, restore and deletion controls must be application-tested even if the provider provides encryption or PITR.

## Independently testable P2 slices

| Slice | Independent acceptance outcome |
|---|---|
| **P2-S1 Compatibility and feasibility spike** | Use synthetic role/resume and transcript fixtures to prove or reject runtime parity: planning, breadth/depth, `[[NEXT_TOPIC]]`, 4,000-character cap, done/exit, interruption, empty-answer, fallback review and exact 0.4 schema. Prove the existing LLM endpoint, cost/quota and provider approval; verify Cloudflare signup/card prompts and Worker Python/TypeScript package feasibility. Preserve transcript-before-summary-before-terminal BC ordering and rerun guards in contract tests. |
| **P2-S2 BC invite action and invitation API** | A synthetic BC action posts an immutable session key and approved context once. The authenticated, idempotent API creates one opaque expiring URL, stores only a token hash, and retries return the same session result. BC stores an error/status attempt or no wrong terminal state on failure. A synthetic email test proves whether the existing BC outbox dynamic-link capability works; unresolved capability is recorded as blocked, not assumed. |
| **P2-S3 Candidate browser checkpointed interview** | An anonymous browser session resumes only with a valid hashed token and is rejected after expiry or state mismatch. It preserves the existing turn-by-turn model flow, exact marker, truncation and empty-answer rules, and durable checkpoints across reloads. It never receives BC credentials and never exposes another session. |
| **P2-S4 Idempotent finalization and BC sync** | Complete, explicit skip, abandon and expiry paths resolve to documented status semantics. One finalizer performs summary/fallback generation once, transcript then summary stream upload, conditional terminal metadata and readback. Repeated callbacks, stale ETags and partial stream success remain safe and recoverable. Existing S5 read-only summary/transcript UI is unchanged. |
| **P2-S5 Security, privacy and reliability UAT** | Synthetic UAT verifies retention/purge/export/restore, rate limits, secret handling, audit-redaction, retries/backoff, accessibility, keyboard flows, cancellation/accommodations, free-tier quota alerts, deployment/rollback and disaster recovery. BC, email, D1 and LLM failure cases have bounded retries and operator-visible sanitized outcomes. |

Status semantics remain unresolved rather than silently decided: at minimum, the team must distinguish `in-progress`, `completed`, `skipped`, `abandoned`, `expired` and `error`; decide whether email failure changes interview status; and define monotonic callback transitions and overwrite authorization.

## Open decisions before P2-S1

1. **Runtime and provider:** approve Cloudflare as a prototype target and a TypeScript port, or identify CPython hosting as a non-negotiable requirement.
2. **Zero-cost model:** prove the existing LLM endpoint's terms, account/card requirements, quota, retention, availability and pricing. There is no evidence yet that inference is free.
3. **Card/signup and plan permanence:** verify the current signup flow and no-card question for Cloudflare and any fallback provider; test plan/quotas at the exact deployment date.
4. **Contract context:** define which approved role/application fields P2-S1 may receive. The current S5/contract shape lacks role/resume context and must not be filled by speculative fields.
5. **Invite authentication:** choose the BC-to-Worker mechanism—OAuth, approved gateway token or another short-lived identity—and set issuer/audience/tenant replay and scope validation.
6. **Email:** confirm BC SMTP/M365 behavior and whether the current email setup can generate/test a dynamic opaque candidate link.
7. **State model:** approve the status vocabulary, terminal-state monotonicity, completed-versus-skipped-abandoned-expired semantics and separate email/interview outcome fields.
8. **Candidate identity and privacy:** decide token lifetime, retry window, retention and purge, whether résumé text is collected/transmitted, export/deletion workflows and accommodation/opt-out handling.
9. **Reliability:** approve retry counts, Cron cadence, partial-sync recovery, backup export cadence and restore targets; decide whether an external queue is needed.
10. **Scope approvals:** HR, security, privacy and environment owners must approve synthetic and real-candidate use before P2 leaves mock/synthetic UAT.

## Conclusion

Cloudflare Pages, Workers and D1 are the strongest genuinely integrated free-tier candidate for a **mock-to-small-synthetic prototype**, provided Cloudflare signup and LLM cost/availability are verified and CPython compatibility is not a requirement. The architecture is decision-ready only as a gated proposal: P2-S1 must confirm runtime, model and provider feasibility; P2-S2 must prove invitation and email behavior; and P2-S3 through P2-S5 must preserve the current interview contract while adding checkpoint, finalization and privacy controls. Phase 2 real-candidate use and production deployment remain explicitly unapproved.

### Sources and access date

The following official sources were used by the research notes and were accessed on 18 December 2026:

- [Cloudflare Workers pricing](https://developers.cloudflare.com/workers/platform/pricing/)
- [Cloudflare Workers limits](https://developers.cloudflare.com/workers/platform/limits/)
- [Cloudflare D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/)
- [Cloudflare D1 limits](https://developers.cloudflare.com/d1/platform/limits/)
- [Cloudflare Pages limits](https://developers.cloudflare.com/pages/platform/limits/)
- [Cloudflare Pages Functions pricing](https://developers.cloudflare.com/pages/functions/pricing/)
- [Cloudflare Python Workers](https://developers.cloudflare.com/workers/languages/python/)
- [Cloudflare Python Worker packages](https://developers.cloudflare.com/workers/languages/python/packages/)
- [Cloudflare Cron Triggers](https://developers.cloudflare.com/workers/configuration/cron-triggers/)
- [Neon pricing](https://neon.com/pricing)
- [Neon history window](https://neon.com/docs/postgres/backup-restore/history-window)
- [PythonAnywhere free accounts](https://help.pythonanywhere.com/pages/FreeAccountsFeatures/)
- [Render free services](https://render.com/docs/free)
- [Business Central HttpClient](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-httpclient)
- [Business Central HttpClient data type](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/methods-auto/httpclient/httpclient-data-type)
- [Business Central service-to-service authentication](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/administration/automation-apis-using-s2s-authentication)
- [Business Central custom API pages](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-develop-custom-api)
- [Business Central email setup](https://learn.microsoft.com/en-us/dynamics365/business-central/admin-how-setup-email)
- [Business Central API limits](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/api-reference/v2.0/dynamics-rate-limits)
