# Skadi MCP

Use Codex CLI or Claude Code with existing Skadi SOC 2 audits. Version 0.2.1 starts one local stdio plugin, connects to Skadi over HTTPS and shares one browser authorization between both harnesses on this Mac. You can upload a selected file by path, follow processing, review drafts and prepare CPA handover. A qualified CPA owns the review, professional judgment and sign-off.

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

### Upgrade from 0.2.0 or 0.1.1

Stop active transfers and close all old sessions. From 0.2.0, keep `~/.skadi-mcp` and the existing Keychain connection. Check the audit before resuming interrupted work. If 0.2.0 lost a session creation reply, it may have no record of the original selection. Verify the intended file again before continuing.

From 0.1.1, in Skadi **Connected apps**, disconnect obsolete harness grants. Remove any separately configured direct server using that harness's settings. The new plugin cannot reuse old harness credentials.

For the public GitHub marketplace, refresh with `codex plugin marketplace upgrade skadi-mcp` or `claude plugin marketplace update skadi-mcp`. For a generated marketplace, rebuild from the reviewed version with the same approved URL into a new folder, keep a backup and replace the old marketplace at its registered path. Run `claude plugin marketplace update skadi-mcp` for Claude Code. Then apply the new version in each CLI you use.

```sh
codex plugin add skadi@skadi-mcp
claude plugin update skadi@skadi-mcp
```

Restart the CLI and verify version 0.2.1. List the selected audits and reconnect if needed. Keep the marketplace and cache private and trusted. Anyone able to change the executable plugin can act with your access.

## Connect and disconnect

1. Ask “Use Skadi to connect and list my selected audits.” The `skadi_connect` tool opens your default browser. Keep the session open. If it times out after five minutes, start again.
2. Verify the Skadi site, **Skadi Local** self-registered client, loopback callback, account and organization. Choose the audits and minimum permissions. Include audit listing to verify the selection. Read the Model and Data Handling Policy and verify your organization's authorization, harness, workspace, model provider, training, retention and logging settings. Check the policy acknowledgment and choose **Allow** only if appropriate.
3. Return to the CLI and run `list_engagements`. Confirm the intended audit before writing. Map confirmation and CPA handover still require separate browser approval.

Ask the plugin to call `skadi_disconnect` to sign out of both CLIs for this endpoint. You can also revoke access in Skadi **Connected apps**. Reconnect after expiry, revocation or a policy change. To switch accounts or permissions, disconnect first and restart other open sessions. Clearing credentials locally does not confirm remote revocation. After an authorization or policy error, interrupted refresh or uncertain sign-out, verify disconnection in **Connected apps**. If another session reconnects, start a new harness session and verify the audit. Never paste browser addresses from sign-in, codes, cookies or tokens into a prompt.

## Upload one selected file

Create a dedicated private directory in your home folder and place only evidence approved for transfer there.

```sh
mkdir -m 700 "$HOME/Skadi Evidence"
```

Choose **Upload evidence** in browser consent and **Read evidence** to follow intake. Give the harness the absolute path to one file directly inside that directory, for example “Use Skadi to upload /Users/example/Skadi Evidence/Review.png to the audit we selected. Follow it until ready.” The harness sees the path and receipt. The plugin reads the file locally and sends the filename and bytes directly to Skadi. Remote read tools can return audit data, including excerpts when requested.

- Use regular, single-link files you own on a local Mac volume with ownership enabled. Avoid ACLs, group or world writes, symlinks, hidden files, secrets and configuration. Use simple ASCII names starting with a letter or digit. Supported extensions include PNG, JPG, JPEG, WebP, GIF, PDF, DOCX, PPTX, XLSX, CSV, TSV, TXT, MD and ZIP. The service may further restrict intake.
- Select one file up to 32 MiB minus 1 KiB. Review ZIP members yourself before transfer. A ZIP is transferred as one file and can yield multiple receipts, subject to the service's 16-file and 32 MiB expanded limits. Check partial results before doing anything else.
- For another directory, create a dedicated folder under your home with mode 0700. In the owner-only directory `~/.skadi-mcp` created on first use, manually create `roots.json` with mode 0600, containing an array such as `["/Users/example/Team Evidence"]`. Use absolute paths with simple, visible directory names. The default stays enabled. Keep broad folders, workspaces and private settings outside the selection. Every eligible direct child may be uploaded without another file prompt.
- Keep the same audit, path and optional retry key for the same action. Without a key the audit and path identify the action. The plugin reserves the selection before requesting an upload session, even if the request is refused. Retry unchanged after a temporary failure. For a changed file, audit or grant, inspect the original audit and use a fresh explicit key only for a new action. Follow the operation with `get_evidence_upload` and each item with `get_evidence`. If the outcome is unknown, verify the audit before any new upload.
- Use the browser Evidence tab if the local path is unsuitable. Never give a tool credentials, file contents or an alternate upload destination.

The plugin trusts the current Mac account and its administrators. Keep shell tools and other same-user software trusted. Directory checks cannot protect against a compromised account, or detect secrets inside a document or ZIP.

[Codex plugin setup](https://developers.openai.com/plugins/build/plugins) · [Claude Code marketplaces](https://code.claude.com/docs/en/plugins/create-marketplace)
