# Skadi MCP

Use Codex CLI or Claude Code with existing Skadi SOC 2 audits. Version 0.4.1 starts one local stdio plugin, connects to Skadi over HTTPS and shares one browser authorization between both harnesses on this Mac. You can upload several explicitly selected files by path, follow processing, read and edit the Enterprise Map, review drafts and prepare CPA handover. A qualified CPA owns the review, professional judgment and sign-off.

**Preview** — Use synthetic data and the endpoint provided for your approved preview. The public default `https://mcp.skadi.ai/mcp` depends on service availability.

## Install

Use a trusted marketplace and a local macOS account with an unlocked login Keychain, a default browser, and Apple's Command Line Tools (`/usr/bin/python3`, Python 3.9 or later). The plugin uses the standard library and system frameworks. Other platforms have no supported credential store in this version. The CLI and browser must run on the same Mac.

For the public default, choose your CLI. For a preview, first generate a marketplace below and substitute its absolute path for `skadi-security/skadi-mcp`.

**Codex CLI**

```sh
codex plugin marketplace add skadi-security/skadi-mcp
codex plugin add skadi@skadi-mcp
codex mcp get skadi
```

**Claude Code**

```sh
claude plugin marketplace add skadi-security/skadi-mcp
claude plugin install skadi@skadi-mcp
claude mcp list
```

Start a new session in a trusted workspace. Expect a single Skadi stdio server. The plugin launches automatically. No separate MCP entry, Engine, harness login command or API key is needed.

### Preview marketplace

From a verified checkout, generate a new directory. Replace the local example with the approved canonical HTTPS URL.

```sh
python3 -I -B scripts/package-skadi-plugins.py ./skadi-preview --url https://localhost:15181/mcp
claude plugin validate ./skadi-preview
```

Keep the generated folder in a trusted location, outside projects. Claude Code can run directly from this folder. Use only one Skadi marketplace per profile. See the [endpoint contract](docs/endpoint.md).

### Upgrade to 0.4.1

Update the Skadi Engine before distributing the matching plugin. Existing connections keep their original permissions. Restart the harness after updating the plugin. For map edits, reconnect and explicitly select **Edit the Enterprise Map and company statement** and **Read the map, risks, controls, and AI Review drafts** for the chosen audit. Existing evidence and review tools also work with an older supported Engine.

Stop active transfers and close all old sessions. From 0.2.1 or 0.2.0, keep `~/.skadi-mcp` and the existing Keychain connection. Continue existing single uploads with the same endpoint and arguments to preserve their operation IDs. Switching to the batch tool starts a separate action. Check the audit before resuming interrupted work. If 0.2.0 lost a session creation reply, it may have no record of the original selection. Verify the intended file again before continuing.

From 0.1.1, in Skadi **Connected apps**, disconnect obsolete harness grants. Remove any separately configured direct server using that harness's settings. The new plugin cannot reuse old harness credentials.

For the public GitHub marketplace, refresh with `codex plugin marketplace upgrade skadi-mcp` or `claude plugin marketplace update skadi-mcp`. For a generated marketplace, rebuild from the reviewed version with the same approved URL into a new folder, keep a backup and replace the old marketplace at its registered path. Run `claude plugin marketplace update skadi-mcp` for Claude Code. Then apply the new version in each CLI you use.

```sh
codex plugin add skadi@skadi-mcp
claude plugin update skadi@skadi-mcp
```

Restart the CLI and verify version 0.4.1. List the selected audits and reconnect if needed. Keep the marketplace and cache private and trusted. Anyone able to change the executable plugin can act with your access.

## Connect and disconnect

1. Ask “Use Skadi to connect and list my selected audits.” The `skadi_connect` tool opens your default browser. Keep the session open. If it times out after five minutes, start again.
2. Verify the Skadi site, **Skadi Local** self-registered client, loopback callback, account and organization. Choose the audits and minimum permissions. Include audit listing to verify the selection. Read the Model and Data Handling Policy and verify your organization's authorization, harness, workspace, model provider, training, retention and logging settings. Check the policy acknowledgment and choose **Allow** only if appropriate.
3. Return to the CLI and run `list_engagements`. Confirm the intended audit before writing. Map confirmation and CPA handover still require separate browser approval.

Ask the plugin to call `skadi_disconnect` to sign out of both CLIs for this endpoint. You can also revoke access in Skadi **Connected apps**. Reconnect after expiry, revocation or a policy change. To switch accounts or permissions, disconnect first and restart other open sessions. Clearing credentials locally does not confirm remote revocation. After an authorization or policy error, interrupted refresh or uncertain sign-out, verify disconnection in **Connected apps**. If another session reconnects, start a new harness session and verify the audit. Never paste browser addresses from sign-in, codes, cookies or tokens into a prompt.

## Read and edit the Enterprise Map

Select your audit and check its current map with `get_enterprise_map_overview`. The results identify the generated snapshot and company edit revision, show counts by node and relation kind, and include the current company statement. Use `list_enterprise_map_items` to filter and page records, then `get_enterprise_map_item` for one block or relation and its available generated citation locations. The older `get_enterprise_map` tool still returns the full effective map.

Authorized editors can add, change or remove systems and their parts, applications, data stores, environments, teams, roles, people, vendors, policies and procedures (`process`). Set block descriptions, categories, ownership, facts and system grouping. Use a patch to preserve fields you leave out. On older maps, some keys or inherited fields can exceed the editor limits. Skadi keeps those records readable and declines changes that cannot preserve them in map history. Relations are directed and can be added or removed. A replacement can carry forward the exact existing label. Replace a relation by removing its ID and adding the new relation in the same batch. Map changes are company statements. Preserve actual evidence and let Skadi show the generated citations separately.

Preview the exact edit or undo with `preview_enterprise_map_change` and review its impact. Removing a system removes its parts and all incident relations, and later edits can block an undo. When the requested changes are clear, send the exact previewed position, change and token to `apply_enterprise_map_change` with a stable idempotency key. If the map changed, read it again and review a new preview before applying. Use `update_enterprise_map_statement` with the statement revision to give context for a future build. Open Skadi to resolve doubtful matches, confirm the map or approve CPA handover.

## Upload selected files

Create a dedicated private directory in your home folder and place only evidence approved for transfer there.

```sh
mkdir -m 700 "$HOME/Skadi Evidence"
```

Choose **Upload evidence** in browser consent and **Read evidence** to follow intake. Give the harness explicit absolute paths to files directly inside that directory.

> Use Skadi to upload "/Users/example/Skadi Evidence/Review.png" and "/Users/example/Skadi Evidence/Access.csv" to the audit we selected in one batch. Show each receipt and follow intake.

Use `upload_local_evidence` with `file_path` for one file. For a batch, call `upload_local_evidence_batch` once with 1–4 paths for one audit. The optional key identifies this whole action.

```json
{
  "engagement_id": "selected-audit-id",
  "file_paths": [
    "/Users/example/Skadi Evidence/Review.png",
    "/Users/example/Skadi Evidence/Access.csv"
  ],
  "idempotency_key": "review-uploads-01"
}
```

The harness sees paths and receipts. Only the plugin reads the files for transfer. It sends each filename and its bytes directly to Skadi in a separate request, in order. It skips repeated selections and never scans folders. Remote read tools can return audit data, including excerpts when requested.

### Files and limits

- Use regular, single-link files you own on a local Mac volume with ownership enabled. Avoid ACLs, group or world writes, symlinks, hidden files, secrets and configuration. Use simple ASCII names starting with a letter or digit. Supported extensions include PNG, JPG, JPEG, WebP, GIF, PDF, DOCX, PPTX, XLSX, CSV, TSV, TXT, MD and ZIP. The service may further restrict intake.
- Each nonempty file must fit a 32 MiB multipart request. Subtract 241 bytes plus the ASCII filename length from 33,554,432 bytes. An oversized file is refused before reading with the exact maximum. A batch can exceed 32 MiB in total. Four maximum-size requests fit the 128 MiB per-minute process allowance if unused. Other traffic, the 12 uploads per minute per source limit and deployment settings can reduce available capacity.
- Allow free local disk space for the largest selected file plus small records. The plugin verifies and streams one anonymous temporary copy at a time in 64 KiB chunks. It never splits a file. Review ZIP members before transfer. One ZIP may yield up to 16 items, with at most 32 MiB expanded, subject to service restrictions.
- For another directory, create a dedicated folder under your home with mode 0700. In the owner-only directory `~/.skadi-mcp` created on first use, manually create `roots.json` with mode 0600, containing an array such as `["/Users/example/Team Evidence"]`. Use absolute paths with simple, visible directory names. The default stays enabled. Keep broad folders, workspaces and private settings outside the selection. Every eligible direct child may be uploaded without another file prompt.
- Use the browser Evidence tab if the local path is unsuitable. Never give a tool credentials, file contents or an alternate upload destination.

### Results and retries

Batch `results` follow the original order with zero-based indexes. A duplicate points to the first matching index, including repeated case aliases on a case-insensitive volume. Each attempted upload has at most one operation ID. ZIP item indexes follow the service receipt order, which can put rejected members first and differ from archive order. An empty or directory-only ZIP returns `empty_zip` with no capture, even when the service operation completed. Check `totals`, each status and any message. Capture and intake are separate. Use `get_evidence_upload` for an operation and `get_evidence` for current intake.

- **Partial or failed** — Check refused items in Skadi. Independent files can succeed. Entries missing or invalid at the initial selection stay excluded on retry. Never restart a partial ZIP automatically.
- **Paused or interrupted** — Check existing operations and the audit. For capacity, wait at least a minute. For authorization errors, verify access in Connected apps. Resume temporary failures with the **same tool, audit, ordered paths and key**, including completed inputs. Keep the key omitted if originally omitted. The plugin processes unfinished inputs before looking up earlier receipts. It never rereads completed files. A waiting operation can receive its original file on retry. A `time_limit` deferral before transfer keeps the waiting operation. If pauses repeat or the outcome is unknown, stop and inspect the operation and the audit’s Evidence tab before proceeding.
- **Earlier results** — A `recorded` row has a saved terminal result whose details could not be refreshed. Its captures are excluded from this response’s totals. A `details_deferred` row includes the previously confirmed status and capture count. Retry unchanged for missing receipt details. Neither row needs a new upload.
- **Retry conflict** — Without a key the audit and original path or ordered list identify the action. Changing the list or order can start a new action. A key locks the selection even after a refusal. After any file, access or audit change, check the original audit first. Use a fresh explicit key only for newly confirmed uploads, excluding prior successes.

The plugin trusts the current Mac account and its administrators. Keep shell tools and other same-user software trusted. Directory checks cannot protect against a compromised account, or detect secrets inside a document or ZIP.

[Codex plugin setup](https://developers.openai.com/plugins/build/plugins) · [Claude Code marketplaces](https://code.claude.com/docs/en/plugins/create-marketplace)
