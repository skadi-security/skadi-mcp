# Plugin and endpoint contract

The plugin exposes one MCP stdio server named `skadi`. Codex resolves `cwd` from `plugins/skadi/codex.mcp.json` against the installed plugin directory. Claude Code expands `${CLAUDE_PLUGIN_ROOT}` in `.mcp.json`. Both launch `/usr/bin/python3 -I -S -B` and the same packaged entry point. No packages are downloaded at launch. Use a trusted release, plugin cache and marketplace.

`python3 -I -B scripts/package-skadi-plugins.py <new-directory>` reproduces both marketplace catalogs, both plugin manifests, launch configurations, skill and client. The generator copies a fixed list of files. Only `client/endpoint.txt` varies with `--url`. The URL must use a lowercase HTTPS hostname, optional non-default port and exact path `/mcp`. The planned default is `https://mcp.skadi.ai/mcp`. Use an approved service with a certificate trusted by the Mac system CA bundle. For disposable localhost tests only, the process accepts an absolute `SSL_CERT_FILE` CA bundle. HTTP redirects are disabled in the client.

The bundled `client/catalog.json` is the public service's 29-tool discovery result, available before login. Update it with the matching server release and compare with authenticated `tools/list`. Workflow calls go to the stateless JSON Streamable HTTP endpoint using protocol 2025-11-25. The local server also provides `skadi_connect`, `skadi_disconnect`, `upload_local_evidence` and `upload_local_evidence_batch`. Local upload arguments never go to a remote path tool.

## Enterprise Map compatibility

Deploy the Engine that advertises `map:write` and the new map tools before distributing the matching plugin. The plugin requests this optional scope only when both verified OAuth discovery documents advertise it. All previous tools and scope names remain available. A new plugin can connect to the previous Engine, which responds that the new tools are unavailable. Older plugins retain the whole-map read and their existing grants.

Scope `assessment:read` serves the new map reads. Browser consent for `map:write` permits editorial writes within the selected audit and the caller's live Skadi role. An existing grant cannot gain the scope through refresh. Scope `map:confirm` still only requests browser confirmation. Neither company edits nor the statement change source evidence, and already-submitted CPA packages stay pinned.

The preview is scoped to the grant, engagement, snapshot, edit sequence and exact change. A rebuild can change the snapshot while leaving the edit sequence alone. Read pages at the same position, following `next_offset`; a stale position requires starting again. The detail tool returns full editable fields and paged citation locations. Only tool arguments go to the Skadi API. The plugin opens no local files for map actions and stores no map data or edit tokens on disk.

Apply returns an operation receipt. Retry a lost reply with identical arguments and the same key or look up the operation if its ID is known. If the receipt reports an unknown outcome, inspect the map and edit history. An unchanged retry cannot write past the original map or company-statement revision. A different edit needs its own authorization, preview and key.

## Browser authorization

The resource is the full MCP URL. Its origin is both issuer and authority for these routes.

| Route | Use |
| --- | --- |
| `/.well-known/oauth-protected-resource/mcp` | Verify the resource, issuer, supported scopes and header authentication |
| `/.well-known/oauth-authorization-server` | Verify issuer, endpoints, client authentication and S256 support |
| `/register` | Register a public client with the exact ephemeral IPv4 loopback callback |
| `/authorize` | Open browser sign-in with state, PKCE challenge and resource |
| `/token`, `/revoke` | Exchange a bound code, rotate refresh credentials or revoke |
| `/mcp` | Call authorized workflow tools |
| `/mcp/uploads/{operation_id}` | Submit one multipart `files` part on the same grant |

The browser can visit a separate Skadi workspace origin for consent, policy and approvals. The callback validates Host, path, state and issuer. One connection is shared per endpoint and macOS user. Security.framework stores credentials in Keychain. Calls serialize under a private directory lock. Before attempting rotation the plugin marks the old refresh credential spent. An interrupted exchange requires reconnecting. A bound process keeps its registration pin across local invalidation, sign-out and denied or cancelled sign-ins. Only that process's successful browser authorization or a new process can switch registrations. Other sessions cannot cancel a pending authorization. A local sign-out without a credential cannot confirm server revocation. Check Connected apps in Skadi.

## Upload recovery

The plugin checks the directory and file metadata, opens a server session and verifies the live audit and operation before reading bytes. It checks the selected file again at open and after reading. A concurrent remote revocation can occur between preflight and transfer. The server checks authority again on POST. The plugin builds the upload destination from the configured origin and validated operation ID. It never follows a supplied alternate URL.

Private files under `~/.skadi-mcp` preserve operation IDs and hashes binding retries to the endpoint, registration, audit, path and file. Since 0.2.1 the plugin persists the selection and derived creation key atomically before the first create request. A lost, malformed or refused reply retains that reservation. An unchanged retry uses the same key. Once a validated operation is known, retries follow it directly, including for existing 0.2.0 and 0.2.1 single-file records. After a refusal requiring changed access, inspect the audit and use a new explicit key for a new action. Keep this directory across upgrades. Deleting it removes local retry protection. If a reply is lost, the client checks the existing receipt. A waiting session can accept the original bytes on an explicit retry. Running, expired, unknown or partial results require inspection. Server receipts have limited retention. Losing a receipt never authorizes a new automatic upload.

### Batch and transport limits

One batch reserves all entries before creating any operation, including duplicate indexes and local refusals. The private record stores hashes of the ordered selection, audit and registration, file fingerprints, independent derived creation keys, operation IDs, verified content digests, terminal status and capture counts. It contains no raw paths, user keys, evidence bytes or credentials. Before the first read, selection relies on device, inode, change time, modification time and size. A digest binds retries once bytes have been verified. Concurrent same-user software is trusted.

Each of at most four inputs can create one server session, read its grant-scoped status and send one `files` part. One ZIP can produce up to 16 items. Their indexes follow service receipt order, with pre-ingest rejections first. A verified complete operation containing an empty items list for a ZIP gives `status: failed`, `operation_status: complete` and `code: empty_zip`. Later files can proceed. Each body has explicit `Content-Length`, at most 32 MiB including 241 bytes of framing plus the ASCII filename. The client checks metadata before reading, copies and hashes in 64 KiB chunks into a mode 0600 file unlinked before writing, checks the source again, syncs the copy and records the digest before HTTPS transfer. Only that private copy is streamed. This uses temporary local disk up to one file in size. Resolve low disk space before retrying.

The server accepts up to 12 uploads per source and 128 MiB per process per minute with a 75-second upload deadline. Sessions wait up to ten minutes for transfer. Batch calls use a shorter 45-second network budget to leave time for CLI responses. Before sending headers the plugin reserves eight seconds plus one second per 2 MiB of multipart body, up to 24 seconds for a maximum body. It checks after preflight, after the local snapshot and after TLS connection. Insufficient time leaves the operation waiting. This estimate cannot guarantee completion on a slow connection. The timer bounds transfer after connection. Batch requests are spaced by at least 350 ms to respect the preview’s shared three requests per second per source. Competing traffic can still cause a capacity pause. DNS, operating system file access, Keychain prompts and CLI timeouts can affect elapsed time. Other sessions wait up to three seconds for the shared lock before reporting busy. The plugin rechecks the current credential for each file and preserves the registration across refresh. It pauses on capacity, authority loss, uncertain results or time pressure. It can reconcile a lost POST response with one receipt lookup. A confirmed HTTP 413 with a waiting operation skips that file on subsequent batch retries. A lost create reply reuses the reserved key. Use identical arguments after a timeout or process exit.

On resume, unfinished entries go first, including any ambiguous operations that need a live check. Confirmed terminal entries can only be queried. The plugin retrieves item details under current authorization and stores no ZIP member lists or evidence IDs in local state. When time runs low after a successful live check in this audit, it can report earlier counts with `details_deferred` and rotate the next receipt lookup to the first skipped input. If access fails or work stops before prior receipts can be checked, `recorded` rows omit those details and counts. After repeated pauses, inspect the operation and Evidence tab before trying again. Never use a fresh key to bypass uncertainty.

Run `/usr/bin/python3 -I -B -m unittest discover -s tests -v` from the checkout on macOS. Tests use disposable directories and synthetic responses.
