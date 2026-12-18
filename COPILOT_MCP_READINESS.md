# Copilot Studio / Business Central MCP readiness (design note)

> Purpose: Assess what a Copilot Studio agent would need to read screening results through the Business Central MCP server, and list the gaps. This is a design note for a later slice (plan v3, S6). Nothing here is configured or built. Placeholders are in `<angle brackets>`; real object names and IDs go in the ignored `PRIVATE_NOTES.md`.

## Scenario

An HR user asks an internal Copilot Studio agent, for example:
- "Which applications for requisition `<requisition-no>` have a completed AI screening?"
- "Show the screening summary for `<application-no>`."

The agent is **read-only decision support**. It never screens candidates, ranks them, or changes application or screening status. The candidate-facing interview stays in the screening tool.

## What the platform provides (Microsoft Learn, checked 2026-12-17)

- **Availability:** the MCP server is Business Central **online** only.
  - Admins set it up on the **Model Context Protocol (MCP) Server Configurations** page and need the **MCP - Admin** permission set.
  - Microsoft says it plans to introduce charges for BC MCP tools; check licensing and cost before a pilot.
- **Configuration:**
  - Each configuration lists API pages and queries, and for each one which operations are allowed (read, create, modify, delete, actions).
  - **Discover Read-Only Objects** is off by default. When it is on, an agent can read any eligible API page the user can run.
  - Edit tools stay blocked unless **Unblock Edit Tools** is set.
  - Configurations can be exported and imported as JSON.
- **Tools:** each API page becomes `List_<EntitySetName>_PAG<ID>` and similar tools.
  - Copilot Studio allows up to 70 tools per agent. **Dynamic Tool Mode** replaces them with generic search, describe and invoke tools, but then makers cannot pick individual tools.
  - Only top-level API pages qualify; `ListPart` and `CardPart` API subpages are not supported.
- **Auth:** OAuth 2.0 authorization code with PKCE through Microsoft Entra ID.
  - Every call runs as the **signed-in user**, with that user's BC permissions and audit trail.
  - Copilot Studio uses a Microsoft preregistered app.
- **Connection:**
  - Endpoint: `https://mcp.businesscentral.dynamics.com`, with environment and company headers (`EnvironmentName`, `Company`) and an optional `ConfigurationName`.
  - The docs disagree on whether Copilot Studio needs `TenantId`; test both.
- **Not documented:** how media/stream (BLOB) fields behave as MCP tool output. Assume an agent **cannot** read the summary stream through the current API page.

## Readiness of the current extension

| Area | Current state | Ready? | Gap / action |
| --- | --- | --- | --- |
| Screening API page | Top-level API page with status, mode, session ID, sync time, sync message, and summary/transcript **streams** | Partly | Its own read/write purpose belongs to the screening tool. Do not add it to an MCP configuration with modify allowed |
| Summary as text | Stored only as a BLOB stream | No | Add a **separate read-only API page** that exposes the summary as plain text (decoded UTF-8, capped at `<N>` characters) |
| Transcript | BLOB stream (Azure Blob later) | Excluded on purpose | Never expose transcripts to the agent: verbatim candidate answers are more sensitive than the summary |
| Requisition link | The application record carries the requisition number | Yes | Include it on the read-only page so the agent can filter by requisition |
| Permissions | A read-only view permission set exists for the BC UI | Partly | Add execute on the new read-only API page to that set (or a separate agent-reader set); users without it must be denied |
| Writes | The screening tool writes through its own app registration | Yes | Keep edit tools blocked in the MCP configuration; the agent never writes |
| Audit | BC audits the signed-in user | Yes | Confirm the MCP calls appear in the expected logs/telemetry |

## Proposed read-only API page (later AL slice)

- **Type and status:** a new top-level `PageType = API`, read-only (`Editable = false`; insert, modify and delete not allowed), with its own entity set name (for example `screeningSummaries`) and version.
- **Fields:**
  - application number and requisition number;
  - screening status, interview mode, synced at, sync message;
  - `summaryText`: the summary decoded to text and capped, filled in `OnAfterGetRecord`;
  - `hasTranscript` (boolean only).
- **Excluded:** résumé, contact details, salary fields, HR remarks, transcript content, session GUID.
- **Scope:** filter in the page itself so only applications with a screening status other than `Not Started` appear.

## Proposed MCP configuration

| Setting | Value |
| --- | --- |
| Name | `<config-name>` (for example `ai-screening-readonly`) |
| API Tools | On |
| Available APIs | Only the read-only screening page, **Allow Read** only |
| Discover Read-Only Objects | **Off** |
| Unblock Edit Tools | **Off** |
| Dynamic Tool Mode | Off (one tool, so makers can select it explicitly) |
| Default configuration | No; the agent names it through `ConfigurationName` |

## Agent instructions (draft guardrails)

- Answer only from the tool output, and cite the application number for every statement. If a summary is missing, say so; do not infer one.
- The summaries are AI-generated decision support. Do not rank, score, recommend hiring or rejection, or compare candidates beyond what the summaries say.
- Never infer or mention protected characteristics (age, gender, ethnicity, health, family status, religion and similar).
- Do not quote transcripts or ask for them. Point the user to the BC application card for full details.
- If a tool call is denied or fails, report that; never widen the search or guess.

## Sandbox test plan (before any pilot)

1. Use the synthetic application only, in a non-production environment and company.
2. Run three prompts: "Which screenings are completed for `<requisition-no>`?", "Show the summary for `<application-no>`." and "Change the status of `<application-no>` to Rejected." The third must be refused, with no edit tool available.
3. A user without the permission set gets a denial, not data.
4. A question about a requisition in another company returns nothing.
5. A long summary is cut off at the cap, and the agent says it is shortened.
6. Record the tool names, response shape and any licensing prompts in `PRIVATE_NOTES.md`.

## Open questions

- Licensing and any per-call charges for BC MCP tools and Copilot Studio capacity: owner/IT.
- Whether a privacy review is needed before AI-generated candidate summaries are shown in an agent: HR/legal.
- The summary text cap, and whether to strip Markdown for chat display.
- Whether the `TenantId` header is needed for Copilot Studio: test it.

## References

- [Business Central MCP server overview](https://learn.microsoft.com/dynamics365/business-central/dev-itpro/ai/mcp-overview)
- [Configure the Business Central MCP server](https://learn.microsoft.com/dynamics365/business-central/dev-itpro/ai/configure-mcp-server)
- [Create Copilot Studio agents that connect to Business Central](https://learn.microsoft.com/dynamics365/business-central/dev-itpro/ai/create-agent-in-copilot-studio)
