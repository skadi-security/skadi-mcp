---
name: skadi
description: Work in an existing Skadi audit from Codex or Claude Code. Use for evidence intake, Enterprise Map, Controls and AI Review, preparing a CPA handover, or answering CPA requests.
---

# Work in Skadi

Start with `list_engagements`. If sign-in is needed, use `skadi_connect`. Ask the user to finish in the browser on this Mac, check the account and organization, choose audits and minimum permissions, review the current Model and Data Handling Policy and confirm their harness, model, training, retention and logging settings. The user makes the consent decision. After approval, list audits again and clarify ambiguous selections. For changed access or policy, have the user verify the old connection in Connected apps and reconnect. If access changed in another session, stop and ask the user to start a new session and verify the audit. Local credential removal does not prove remote revocation. Keep browser sign-in URLs, credentials and callback parameters out of conversation.

- For a file the user explicitly selected, call `upload_local_evidence` with only `engagement_id`, the absolute `file_path` on this Mac and an optional stable `idempotency_key`. The default directory is `~/Skadi Evidence`. Have the user place the selected file directly in a trusted directory. Never inspect, enumerate, move, encode or read the file yourself, modify the directory settings, or use a shell to transfer it. A ZIP may return multiple receipts.
- Keep the exact same arguments on retries. A refusal or lost reply can leave a reservation. Never change the file or key to bypass a retry conflict. Check the original audit first and use a fresh explicit key only for a new user-selected upload. Use `get_evidence_upload` to check a known operation. Check the audit before taking any further action on an unknown or partial outcome. With read access, follow each evidence ID with `get_evidence` for intake status. Request excerpts only when needed.
- Use the browser Evidence tab for other uploads. A browser upload has its own status in `list_evidence`. A direct session from `create_evidence_upload` is separate from the local upload tool.
- Start the Enterprise Map build when the evidence is ready. Follow the work ID. Read the map and listed risks in Skadi before proceeding. Share the browser confirmation link with the user when Skadi asks for approval.
- Inspect the controls, saved responses, and AI Review results with citations and freshness. Help the user record factual explanations and link relevant evidence. Start only the intended control reviews and follow their work IDs. AI Review drafts aid the CPA's review and judgment.
- Preview the CPA handover and share its Skadi confirmation link when the user requests submission. The eligible user reviews the package and confirms it in Skadi. Follow the operation through completion and distinguish the pinned CPA version from later drafts.
- Open the exact CPA request before proposing a reply. Send the user's intended reply and attach only evidence they explicitly selected for that request. Replies are visible to the CPA on the thread.
- On explicit request use `skadi_disconnect` to sign out of both local harnesses. Connected apps in Skadi also supports revocation. Never ask for or expose access tokens, refresh tokens, browser cookies, or OAuth callback URLs.
