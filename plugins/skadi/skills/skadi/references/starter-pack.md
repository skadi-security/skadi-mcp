# First Enterprise Map starter pack

Use existing originals that describe the systems in scope. Ask for the version actually in force on the **Type I** as-of date or all applicable versions across the **Type II** period, including effective dates and actual change points. Record gaps if unavailable. Never substitute later versions or draft, generate, re-create, backdate or retroactively approve policies, procedures, risk or control registers, records or other evidence for the audit. Collect genuine records of execution separately. A policy date or approval cannot show that a control operated.

Prefer direct, unannotated screenshots of source dashboards or panels that safely show the relevant context. Capture each view separately. If screenshots are unavailable or insufficient, save one original download, unchanged native export or existing original per file. Keep its filename and bytes. Use an authorized source browser, read-only Bash or CLI, or another authorized source MCP. A source CLI or MCP can deliver the original download bytes. For example, keep an identity provider's downloaded `Access-reviews-prod-2026-Q1.jsonl` in approved storage. Never copy its event fields from a tool response into a new JSONL file, even if every field matches. Never summarize, reconstruct, merge, annotate, stitch, reserialize, convert or add descriptions to evidence. Keep file notes and descriptions separately.

## What to look for

Filenames, formats and file counts are suggestions. Coherent sections of one existing document can satisfy several needs. Look for a full description of each required subject. A settings screenshot, a single ticket or a list of policy titles cannot supply that context.

| Required need | Suggested file | What to request |
| --- | --- | --- |
| System description (`system_description`) | `Service-prod-2026-03-31.md` | Service purpose and users, audit boundary and exclusions, environments, systems, data stores, external dependencies, data types and directed flows with their purpose. |
| Security policies (`security_policies`) | `Security-policies-v3.pdf` | Actual policy texts covering access, changes, incident handling and data protection. Include scope, owner, version, approval and effective dates where stated. |
| Risks and controls (`risks_and_controls`) | `Risk-control-matrix-Q1.xlsx` | Existing risk register or control matrix with actual risk and control descriptions, actions, owners and frequency or trigger. Keep only links the source states. Never infer risks from controls or execution from a description. |
| People and roles (`people_and_roles`) | `Service-ownership-Q1.csv` | Org chart, roster, RACI or ownership assignments showing system owners, teams and who performs, approves and reviews each activity. |

| Recommended need | Suggested file | What to request |
| --- | --- | --- |
| Vendors and subprocessors (`vendors_and_subprocessors`) | `Service-vendors-Q1.xlsx` | Each dependency, service provided, relationship or responsibility, data handled and owner where available. |
| Records from the audit period (`period_records`) | `Access-reviews-prod-2026-Q1.csv` | Dated tickets, completed access reviews, change approvals or logs showing actual actions, decisions, outcomes and exceptions. Initial samples cannot establish operation throughout the period. |

## Fields to find in existing originals

Record a missing historical System Description as a gap. If the user specifically requests a new System Description, help prepare it from verified sources, cite those sources, flag uncertainties and state its coverage. Clearly label it as newly prepared, give the actual preparation date and have the owner review it. Use the local Skadi MCP client to upload the reviewed file as a System Description only on the user's explicit selection for the verified audit. Never use it as historical proof of operation. This exception applies only to the System Description.

Look for these details in an existing description. Preserve the source's actual flow directions.

```text
Version or effective date | Coverage | Owner or approval if documented
Service | Purpose | Users | In scope | Out of scope | Environments
System or store | Environment | Function | Data types | External dependencies
From | To | Data type | Purpose | Source and section
```

Use these field lists to locate information in existing registers. Leave unsupported details unknown. Do not create missing registers.

```text
Risk ID | Risk description | Risk owner | Source-stated control IDs
Control ID | Description | Action and object | Owner | Frequency or trigger
System or activity | Owner | Performer | Approver | Reviewer
Vendor | Service | Relationship | Data handled | Owner
Record ID | Date and time | System | Action | Decision | Outcome | Exceptions
```

## Organize local copies by engagement

After verifying the engagement, use its title and period within the approved destination. For example, for “Atlas SOC 2” in Q1 2026, the user could keep authorized copies together like this.

```text
/Users/example/Skadi Audits/Atlas SOC 2 2026 Q1/
    System Description/
    Policies/
    Period Records/
    Upload Ready/
        Access-reviews-prod-2026-Q1.csv
```

Use private subfolders only for material collected. Group by source and period if clearer. Ask the user to place files there if the download location is outside your control. Never reorganize existing local files on your own.

To upload from this example, the user can configure just `/Users/example/Skadi Audits/Atlas SOC 2 2026 Q1/Upload Ready` as a dedicated private root following the [public README](https://github.com/skadi-security/skadi-mcp/blob/main/README.md#files-and-limits). The user controls `~/.skadi-mcp/roots.json`. A parent root never covers nested files. Have the user place only selected, reviewed copies directly in that folder and specify each absolute file path and the intended audit. A folder name never establishes audit identity or upload consent.

## Choose copies and check coverage

Prefer a readable PNG or JPEG for direct screenshots. Eligible native files can include a text-readable PDF or DOCX policy, an XLSX register or a source CSV, TSV or TXT export. JSON, JSONL, NDJSON, LOG, YAML, YML and XML can be original source downloads. Their extensions are outside the local upload allowlist. Keep unsafe or unsupported originals in approved storage. If the source offers a safe direct CSV export that covers the need, collect it as a separate original. A safe direct screenshot may also cover the need. Record a gap when suitable material is unavailable. Never leak, silently alter, convert, rename or wrap a file in ZIP to bypass intake rules. Have the user review each file and every member of an existing eligible ZIP for sensitive content. See the [local file limits](https://github.com/skadi-security/skadi-mcp/blob/main/README.md#files-and-limits).

Keep each source filename. Use originals with eligible ASCII filenames and request a supported direct source export if the name cannot be accepted. An optional index can track provenance separately from the evidence.

```text
Filename | Source system | Environment | Scope | As-of date or period | What it shows | Source filters and sampling | Coverage limits
```

Verify receipts with `get_evidence_upload` when an operation ID is available. Check `list_evidence` and `get_evidence` in the selected audit for current intake. Identify checklist items you could not locate and distinguish them from gaps reported in Skadi or a build response. Intake status alone establishes neither coverage nor sufficiency. Never assume intake metadata includes a needs assessment.

Ask specifically for what is missing, such as “Can the owner provide the access policy in force before the May revision, including its effective date?” Recheck intake after additions. If the user wants to proceed with gaps, explain the exact missing needs reported by Skadi and obtain agreement to that set before passing it to `start_map_build` in `acknowledge_missing_evidence_needs`. If the set is unclear or changes, verify it again with the user. Never guess or acknowledge every category by default.

## Upload examples

Use the locally installed Skadi MCP client for all Skadi actions in these examples. Browser sign-in grants access. The user separately confirms the audit and period and selects reviewed absolute paths for transfer. If a required tool or permission is unavailable, stop and explain setup or access. The local upload tools are the only transfer route.

### First upload to the Evidence library

For the verified audit `atlas-q1`, the user selects a direct panel capture and a CSV export downloaded unchanged from the source. Pass their reviewed paths to `upload_local_evidence_batch`.

```json
{
  "engagement_id": "atlas-q1",
  "file_paths": [
    "/Users/example/Skadi Evidence/Access-review-prod-2026-Q1.png",
    "/Users/example/Skadi Evidence/Access-reviews-prod-2026-Q1.csv"
  ],
  "idempotency_key": "atlas-q1-initial-01"
}
```

Check batch receipts and current intake. If the PNG is `ready` and the CSV is still processing, report both states. Both files go to the Evidence library. Leave controls unlinked.

### Upload a newly prepared System Description

The user specifically requested a new System Description for `atlas-q1`. Its title marks it as newly prepared, its actual preparation date and coverage are visible, and it cites verified sources. The owner reviews it and the user explicitly selects the reviewed file for upload as a System Description. Call `upload_local_evidence`.

```json
{
  "engagement_id": "atlas-q1",
  "file_path": "/Users/example/Skadi Evidence/System Description - Prepared 2026-04-15.pdf",
  "idempotency_key": "atlas-q1-system-description-01"
}
```

Verify the upload and intake. Keep the historical System Description gap visible and never cite the new description as historical proof of operation.

### Add evidence to a specific control

The user asks to attach a reviewed access review capture to the Atlas Q1 production access review control. Resolve the control with `list_controls` and `get_control` in `atlas-q1`, and ask if multiple controls fit. Once confirmed, reuse the existing evidence ID if the original is already verified in this audit. Otherwise call `upload_local_evidence` with `engagement_id`, the reviewed `file_path` and an optional stable upload key. Verify the receipt and match the evidence ID through `list_evidence` and `get_evidence`.

When `get_evidence` confirms `ready` and the file is still unlinked, call `update_control_response` with the verified control key and evidence ID. Use a separate stable key for each link and omit `explanation`.

```json
{
  "engagement_id": "atlas-q1",
  "control_key": "ACCESS-04",
  "evidence_id": "evidence-access-review-q1",
  "idempotency_key": "atlas-q1-access-04-link-01"
}
```

Re-read `get_control` to confirm the attachment. If it fails or remains unverified, report the uploaded file and unresolved link separately. Keep the verified evidence ID for a linking retry and skip re-upload.
