# Skadi MCP

Use Skadi from Codex CLI or Claude Code to work in existing SOC 2 audits. The plugin connects to Skadi over MCP and includes a shared `skadi` workflow skill for evidence intake, Enterprise Map, Controls and AI Review, CPA handover, and CPA requests. AI Review drafts support the qualified CPA who reviews the work, owns professional judgment, and signs.

**Preview.** Use the HTTPS MCP URL supplied by Skadi for your approved preview and synthetic audit data. The planned production endpoint is `https://mcp.skadi.ai/mcp`. The default packaging URL reflects that plan. Availability depends on the service launch.

## Install the plugin

Use the public GitHub marketplace for the default endpoint. For a preview, first generate a separate marketplace and use its path in the `marketplace add` commands.

**Codex CLI**

```sh
codex plugin marketplace add skadi-security/skadi-mcp
codex plugin add skadi@skadi-mcp
```

Run `codex mcp login skadi` to authenticate, then start a new Codex session. Use `/mcp` to see the configured server.

**Claude Code**

```sh
claude plugin marketplace add skadi-security/skadi-mcp
claude plugin install skadi@skadi-mcp
```

Start a new Claude Code session. Open `/mcp`, select Skadi, and choose **Authenticate**.

The GitHub marketplace distributes the plugin directly. Vendor catalog listings follow their own submission and review processes. [Codex marketplace setup](https://developers.openai.com/plugins/build/plugins) · [Claude Code marketplace setup](https://code.claude.com/docs/en/plugins/create-marketplace)

### Update the GitHub marketplace installation

**Codex CLI**

```sh
codex plugin marketplace upgrade skadi-mcp
codex plugin add skadi@skadi-mcp
```

**Claude Code**

```sh
claude plugin marketplace update skadi-mcp
claude plugin update skadi@skadi-mcp
```

Start a new session after updating.

### Generate a marketplace for a preview

From a checkout of this package, use Python 3 and a destination that does not exist yet. Replace the value of `SKADI_MCP_URL` with the approved canonical HTTPS endpoint. This example assumes a trusted local HTTPS service on port 15181.

```sh
SKADI_MCP_URL=https://localhost:15181/mcp
python3 scripts/package-skadi-plugins.py ./skadi-preview --url "$SKADI_MCP_URL"
```

Add `./skadi-preview` in place of `skadi-security/skadi-mcp` in the install commands. Use a separate CLI profile for each preview or remove the existing `skadi-mcp` marketplace before switching. Install either the plugin or the direct connection in a profile so the same server appears only once. The reproducible layout and OAuth endpoints are described in the [endpoint and configuration contract](docs/endpoint.md).

### Update a generated preview marketplace

A generated marketplace uses files on disk. From your public package checkout, pull the latest source and generate into a new directory using your existing approved preview URL. Copy the generated files into the directory already registered in your CLI. Substitute your own paths and URL in this example.

```sh
git pull --ff-only
SKADI_MCP_URL=https://localhost:15181/mcp
python3 scripts/package-skadi-plugins.py ./skadi-preview-new --url "$SKADI_MCP_URL"
cp -R ./skadi-preview-new/. ./skadi-preview/
```

In Codex, run `codex plugin add skadi@skadi-mcp` again. In Claude Code, run `claude plugin marketplace update skadi-mcp` followed by `claude plugin update skadi@skadi-mcp`. Start a new session after updating.

### Connect directly

For a connection without the bundled workflow skill, use the approved endpoint as `SKADI_MCP_URL` and run the commands for your client.

```sh
codex mcp add skadi --url "$SKADI_MCP_URL"
codex mcp login skadi
```

```sh
claude mcp add --transport http --scope user skadi "$SKADI_MCP_URL"
```

In Claude Code, open `/mcp`, select Skadi, and choose **Authenticate**. [Codex MCP setup](https://learn.chatgpt.com/docs/extend/mcp?surface=cli) · [Claude Code MCP setup](https://code.claude.com/docs/en/mcp)

## Authorize Skadi in your browser

1. Sign in to Skadi in the browser your client opens. Check the client name, callback destination, Skadi account, and organization. Select only the audits and permissions the client needs.
2. Read Skadi’s **Model and Data Handling Policy**. Check your organization’s sharing permissions and your client, model provider, workspace, training, retention, and logging settings. A tool call can return audit content to the client you authorize. Acknowledge the current policy and choose **Allow**.
3. Return to your client and ask “Use Skadi to list the audits I granted access to.” If an audit is missing, check your organization and reconnect with that audit selected. To use a new policy version or change access, reconnect through the client.

Skadi checks the grant and your current audit assignments and role on tool calls. Map confirmation and CPA handover require browser approval. Open **Connected apps** in Skadi and choose **Disconnect** to end the grant. Keep access tokens, refresh tokens, browser cookies, and callback URLs out of chats and logs.

## Upload a file from a local Skadi instance

Your local Skadi Engine checkout must include support for `upload_local_evidence`. Follow the Engine's local Make runbook. Stop an existing run with `make down` using its original run directory and ports, then start a fresh TLS run with `make up-sim` and both the Engine and HTTPS proxy listening on loopback. Set `SKADI_MCP_LOCAL_UPLOAD_ROOT` to an approved, dedicated private evidence directory on a volume that enforces ownership. The Engine user must own the directory with mode `0700`. Place the selected regular file directly in that directory.

Point the plugin at the local HTTPS endpoint and authenticate in the browser. Select the audit and grant **Upload evidence**. Grant **Read evidence** to follow processing. In Codex or Claude Code, ask “Use Skadi to upload this file to my selected audit” and provide the file's absolute path as seen by the Engine. The connected server must advertise `upload_local_evidence`. The client passes the audit ID, file path, and retry key. The Engine reads and uploads the bytes directly and returns evidence IDs and status.

The GitHub package updates the client skill. Local path access requires the separately updated and configured local Engine. For remote previews and hosted instances, use the HTTPS upload session or the browser Evidence tab.
