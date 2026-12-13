# Endpoint and configuration contract

Skadi MCP uses Streamable HTTP. The default client URL is the planned production endpoint, `https://mcp.skadi.ai/mcp`. During preview, use only the canonical HTTPS URL supplied for the approved environment. The server URL in `plugins/skadi/.mcp.json` is shared by Codex CLI and Claude Code. It contains a single HTTP server named `skadi` and uses OAuth discovery.

## Marketplace layout

- Codex discovers the repository catalog at `.agents/plugins/marketplace.json` and loads `plugins/skadi/.codex-plugin/plugin.json`.
- Claude Code discovers `.claude-plugin/marketplace.json` and loads `plugins/skadi/.claude-plugin/plugin.json`.
- Both catalogs use the relative path `./plugins/skadi`. Both plugins share `plugins/skadi/.mcp.json` and `plugins/skadi/skills/skadi/SKILL.md`.

Run `python3 scripts/package-skadi-plugins.py <new-directory>` from the source package to reproduce the marketplace layout. Add `--url https://localhost:15181/mcp` for an approved local HTTPS instance. For a given URL the six generated files are byte-identical. The URL must use HTTPS and end in `/mcp`, without user information, a query, or a fragment.

## Service discovery and authorization

Let `ORIGIN` be the HTTPS scheme and authority from the MCP URL, including its port when specified. The issuer is `ORIGIN` and the OAuth resource is `ORIGIN/mcp`.

| Request on the MCP origin | Purpose |
| --- | --- |
| `POST /mcp` | MCP requests. An anonymous request receives HTTP 401 and a Bearer challenge pointing to the protected-resource document. |
| `GET /.well-known/oauth-protected-resource/mcp` | Advertises the OAuth resource, authorization server, and supported scopes. |
| `GET /.well-known/oauth-authorization-server` | Advertises the issuer, OAuth endpoints, and client registration capabilities. |
| `GET /authorize` | Starts browser authorization. |
| `POST /register`, `POST /token`, `POST /revoke` | Registers eligible public clients, issues or refreshes tokens, and revokes a grant. |
| `POST /mcp/uploads/{operation_id}` | Accepts multipart `files` with the upload session’s grant token. Use the exact session URL returned by Skadi. |

Skadi uses authorization code with PKCE S256 for native public clients. It supports the designated Codex and Claude client metadata documents and loopback redirects for dynamically registered clients. Clients should follow the advertised metadata and keep the resource URL consistent throughout authorization and MCP requests. The browser workspace can have a separate origin. It hosts Skadi sign-in, the policy, consent, approvals, and Connected apps. [MCP authorization](https://modelcontextprotocol.io/specification/latest/basic/authorization)

For a Skadi-operated instance, the server’s MCP origin is the HTTPS origin without a path. Its hostname must be in the serving host allowlist. The browser workspace base URL is the origin serving Skadi sign-in and consent. The server requires the CPA submission gate to be enforced. The MCP origin is disabled by default. Client configuration only takes the full `/mcp` URL.

GitHub source publication makes the marketplace files available to clone or install. OpenAI and Anthropic catalog submissions have separate package and service review requirements. The live HTTPS endpoint, browser sign-in, and approved OAuth client and redirect settings must be available for any catalog release. [OpenAI plugin submission](https://developers.openai.com/plugins/deploy/submission) · [Claude Code marketplace hosting](https://code.claude.com/docs/en/plugins/create-marketplace#host-your-marketplace)
