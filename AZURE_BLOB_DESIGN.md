# Azure Blob transcript storage (design note)

> Purpose: Describe how screening transcripts could move from a Business Central BLOB field to Azure Blob Storage, with BC keeping only a reference. This is a design note for a later slice (plan v3, S6). Nothing here is built, and no Azure resources exist for it. Placeholders are in `<angle brackets>`; real values go in the ignored `PRIVATE_NOTES.md`.

## Current state (v0.4-poc)

- The transcript JSON (questions and answers, no résumé text, no local sync state) is uploaded to a BLOB field on the application record. The summary goes to a second BLOB field.
- Both are optional per configuration (`BC_FIELD_TRANSCRIPT`). Users view them through the extension's read-only AI Screening UI.
- Byte-for-byte downloads have been verified in the sandbox.

## Goal and scope

- Store the **transcript** in Azure Blob Storage. BC keeps a **reference** (path, hash, time), not the content.
- Keep the **summary** in BC. It is small, shown inline in the viewer, and needed by HR without another service.
- Never store SAS tokens, account keys or full signed URLs anywhere, BC included.
- Keep the BC BLOB as a fallback until the Azure path is verified in a sandbox.

## Storage account

| Setting | Proposal | Why |
| --- | --- | --- |
| Account | Dedicated StorageV2 account `<storage-account>` in `<region>`, the same data-residency region as the BC environment | Keeps candidate data in region and separate from unrelated data |
| Redundancy | `<LRS or ZRS>` (owner decision) | Transcripts are reproducible only by re-interviewing, so ZRS is safer |
| Container | One private container, `<container>` (for example `screening-transcripts`) | No public access |
| Shared key access | **Disabled** (`allowSharedKeyAccess = false`) | Forces Microsoft Entra ID auth; account and service SAS stop working |
| Public blob access | Disabled | No anonymous reads |
| TLS / transfer | HTTPS only, minimum TLS 1.2 | Standard |
| Soft delete | Blob and container soft delete, `<7–30>` days | Recovers accidental deletes; counts toward retention |
| Versioning | Off at first; resync never overwrites (see below) | Keeps one copy per session |
| Logs | Diagnostic settings (read, write and delete) to `<log-analytics-workspace>` | Shows who read a transcript |

User delegation SAS is also out of scope. An Azure Policy (or a periodic check) should keep shared key access disabled.

## Blob naming

- Path: `<container>/<application-no>/<session-guid>/transcript.json`.
- No candidate names, emails or other personal details in paths or metadata. The application number and session GUID already link the blob to the BC record.
- `Content-Type: application/json`. Metadata: `schema` (`screening-session/0.4`) and `sha256` (hex digest of the uploaded bytes).

## Identities and roles (Microsoft Entra ID, RBAC)

| Caller | Identity | Role and scope |
| --- | --- | --- |
| Screening tool (writer) | Managed identity if it runs on Azure compute; otherwise an app registration using client credentials (the same pattern as the BC client) | `Storage Blob Data Contributor` on the **container only**, or a custom role with read and write but no delete |
| BC extension (reader) | An app registration used by BC (BC online has no managed identity); its secret or certificate is kept in BC isolated storage, never in a table field | `Storage Blob Data Reader` on the container only |
| Retention / cleanup | A lifecycle management policy (no identity needed); optional cleanup job with its own identity | `Storage Blob Data Contributor` on the container, only if the job exists |

- Token scope for storage is `https://storage.azure.com/.default`.
- Entra-authorized REST calls need `x-ms-version` `2017-11-09` or later; pin one recent version.
- Separate writer and reader identities keep BC unable to change transcripts.

## Write flow (screening tool, stdlib only)

1. Run the interview and save the local run, as today.
2. `PUT https://<storage-account>.blob.core.windows.net/<container>/<path>` with:
   - `Authorization: Bearer <token>`, `x-ms-version`, `x-ms-blob-type: BlockBlob`, `Content-Type: application/json`;
   - `x-ms-meta-sha256`;
   - `If-None-Match: *`, so an existing blob is never overwritten.
3. A `409` (blob exists) on `--bc-resync`: read the blob's `sha256` metadata. If it matches, treat the upload as done; if not, fail with a clear, redacted message.
4. Write the BC reference fields (below) through the API page, then the summary, then the terminal status: the same order and `Error` handling as today.
5. Record `bc_sync.transcript = "azure_blob"` locally, with the path and hash and never a URL with a signature.

`urllib` can make all of these calls, so the stdlib-only rule holds.

## BC reference fields (later AL slice)

| Field | Type | Notes |
| --- | --- | --- |
| Transcript Storage | Enum: `BC BLOB`, `Azure Blob` | Tells the UI where to read from |
| Transcript Blob Path | Text[250] | Container-relative path only: no host, no query string, no SAS |
| Transcript SHA256 | Text[64] | Checked after every download |
| Transcript Stored At | DateTime | Set by the client after a successful upload |

## Read flow (BC "Download Transcript")

1. The user needs the AI Screening view permission set. BC permissions are the gate, because BC reads with its own app identity.
2. BC gets an Entra token for its reader app (client credentials), then calls `GET` on the blob with `Authorization: Bearer` and `x-ms-version` through `HttpClient`.
3. BC computes the SHA-256 of the response and compares it with the stored hash. On a mismatch, show an error and do not download.
4. Stream the bytes to the user unchanged, as the S5 download does today.

Check whether the System Application's Azure Blob module accepts an Entra bearer token. If it does not, call the REST API directly with `HttpClient`.

## Network

- BC online calls out from Microsoft-managed addresses that are not practical to allowlist, so a storage firewall that allows only BC is hard to keep correct.
- **Proposal:** public endpoint, with Entra ID, RBAC, HTTPS and shared key disabled as the controls.
- **Alternative:** if policy requires private networking, put a small Azure Function (managed identity, private endpoint to storage) in front of reads. BC then calls the function with an Entra token.

## Retention and deletion

- **Retention period:** `<N>` days after the application is closed, matching the organization's recruitment data retention policy (HR/legal to confirm).
- **Lifecycle rules:** move to the cool tier after `<30>` days, and delete after `<N>` days since creation.
- **When an application is deleted or anonymized in BC:** delete its blob. Either an extension event calls Delete Blob with a dedicated cleanup identity, or a scheduled reconciliation job removes blobs whose application no longer exists.
- **Legal hold or immutability:** only if a policy requires it; it conflicts with delete-on-request.

## Migration

- **Phase 1:** dual write. Azure Blob is primary when configured, and the BC BLOB stays a fallback. The UI reads from whichever the storage field names.
- **Phase 2:** after a sandbox check (upload, resync with the same hash, download hash match, a denied read without the role, lifecycle delete), stop writing the BC BLOB.
- **Existing BC BLOB transcripts:** keep them until their retention ends, or migrate them with a one-off script that writes the blob first, then the reference, then clears the BLOB.

## Open questions

- Retention period and the deletion trigger: HR/legal.
- Redundancy (LRS or ZRS), and the subscription or resource group: owner/IT.
- Whether the BC-side secret may sit in isolated storage, or must come from a key vault: IT/security.
- Private networking requirement (see Network).
- Whether the summary should also move later (it is currently kept in BC on purpose).

## References

- [Authorize access to blobs using Microsoft Entra ID](https://learn.microsoft.com/azure/storage/blobs/authorize-access-azure-active-directory)
- [Versioning for the Azure Storage services (`x-ms-version`)](https://learn.microsoft.com/rest/api/storageservices/versioning-for-the-azure-storage-services)
- [Integrating Business Central with Azure services](https://learn.microsoft.com/dynamics365/business-central/dev-itpro/developer/integration-azure-overview)
