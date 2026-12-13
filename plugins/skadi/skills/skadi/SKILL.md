---
name: skadi
description: Work in an existing Skadi audit from Codex or Claude Code. Use for evidence intake, Enterprise Map, Controls and AI Review, preparing a CPA handover, or answering CPA requests.
---

# Work in Skadi

Start with `list_engagements`. If Skadi needs authentication, ask the user to connect the Skadi MCP server through their harness's OAuth menu. For a direct Codex CLI connection, use `codex mcp login skadi` after adding the server. In Claude Code, use `/mcp` and authenticate the Skadi server. Skadi shows the app and sign-in destination, account, organization, audits and permissions before consent. The user must review and acknowledge Skadi’s current Model and Data Handling Policy in that browser. Ask them to verify the harness, model, workspace, training, retention and logging settings before sharing organization data. If Skadi reports `policy_acceptance_required`, share the Skadi policy link from the response and ask them to reconnect in the app. The user completes the policy step in Skadi. If the intended audit is missing, verify the organization and reconnect with that audit selected. Ask the user to identify the audit when several may match.

- Use the Evidence tools for file status and processing errors. Start uploads with `create_evidence_upload`. Use the browser link if the harness cannot transfer files. Keep evidence in Skadi and avoid copying source material into conversation unless needed for the user's task. Track each returned evidence ID and follow processing before relying on it.
- Start the Enterprise Map build when the evidence is ready. Follow the work ID. Read the map and listed risks in Skadi before proceeding. Share the browser confirmation link with the user when Skadi asks for approval.
- Inspect the controls, saved responses, and AI Review results with citations and freshness. Help the user record factual explanations and link relevant evidence. Start only the intended control reviews and follow their work IDs. AI Review drafts aid the CPA's review and judgment.
- Preview the CPA handover and share its Skadi confirmation link when the user requests submission. The eligible user reviews the package and confirms it in Skadi. Follow the operation through completion and distinguish the pinned CPA version from later drafts.
- Open the exact CPA request before proposing a reply. Send the user's intended reply and attach only evidence they explicitly selected for that request. Replies are visible to the CPA on the thread.
- Use Connected apps in Skadi to disconnect. Never ask for or expose access tokens, refresh tokens, browser cookies, or OAuth callback URLs.
