# First Enterprise Map starter pack

Use existing material that describes the systems in scope. Ask for the version actually in force on the **Type I** as-of date or all applicable versions across the **Type II** period, including effective dates and actual change points. Record gaps if unavailable. Never substitute later versions or draft, generate, re-create, backdate or retroactively approve policies, procedures, risk or control registers, records or other evidence for the audit. Collect genuine records of execution separately. A policy date or approval cannot show that a control operated.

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

## System Description and register fields

**Sole drafting exception** — If the organization lacks a suitable System Description, help assemble a new one from existing sources and verified facts. Label it as newly assembled, date it truthfully, state the coverage period or as-of date, cite sources, flag unresolved facts and have the owner verify it. Never present it as a contemporaneous original or evidence of control operation. Maintain read-only source access, authenticity and confidentiality throughout.

Use these headings for that narrative. Record each flow in its actual direction.

```text
Preparation date | Coverage | Owner verification | Sources | Unresolved facts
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

Prefer text-readable PDF, DOCX or Markdown for documents, CSV or XLSX for tables, CSV, JSON or JSONL for logs and exports, and readable PNG or JPEG for captures. Local upload accepts CSV but excludes JSON and JSONL. Preserve native originals and ask for an existing supported export or use the browser only if it accepts the format. Never disguise a file by renaming it. A supported ZIP is optional. Have the user review each sanitized copy and every member before upload.

Use simple ASCII filenames identifying subject, environment and date or period. An optional index can track provenance separately from the evidence.

```text
Filename | Source system | Environment | Scope | As-of date or period | What it shows | Filters and sampling | Redactions and other changes
```

Check `list_evidence` and `get_evidence` for successful intake. Identify checklist items you could not locate and distinguish them from gaps reported in Skadi or a build response. Intake status alone establishes neither coverage nor sufficiency. Never assume intake metadata includes a needs assessment.

Ask specifically for what is missing, such as “Can the owner provide the access policy in force before the May revision, including its effective date?” Recheck intake after additions. If the user wants to proceed with gaps, explain the exact missing needs reported by Skadi and obtain agreement to that set before passing it to `start_map_build` in `acknowledge_missing_evidence_needs`. If the set is unclear or changes, verify it again with the user. Never guess or acknowledge every category by default.
