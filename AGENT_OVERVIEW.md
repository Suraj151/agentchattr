# Agent overview

Open **Agents** in the chat header. The dashboard uses local CLI records from the configured working directory. It reports working, tool use, idle, offline and missing signals. The timestamps belong to the source records. A worker that finished remains in the session list. Codex context is an estimate based on the latest request. Claude can report remaining percentages with the status line. A missing measurement stays blank.

## Desktop setup

Open the AgentChattr desktop app. The default local room on port 8300 starts the private panel on 8312 for enrolled Ubuntu installations. Ordinary browser tabs cannot pair or review requests. Use **Approvals → Pair** and confirm only an Ubuntu prompt you requested. Pairing lasts up to eight hours. Restarting the panel clears it.

Open **Agents** to select a model or permissions for the next launch. Review the proposed change in **Approvals**. Saving a preset does not approve commands. The current agent keeps its settings until relaunched.

## Approval routing

Review the complete request before granting permission. **Run once** or **Allow once** applies to the displayed request. **Deny** can include feedback. **Use terminal** sends the decision to the CLI. Use **Review privately** for masked requests. See [desktop recovery](DESKTOP.md) if you closed a window during review. The original five-minute deadline still applies.

## Verification

Run `python -B -m unittest discover -s tests` with the installation environment. Run `python3 -B tests/browser/overview.py` with Chrome and websockets installed. These use synthetic requests. No live approval is required.

## Local trust boundary

The private panel requires the native desktop and Ubuntu authentication. Local hook requests and replies use a per-run HMAC key stored with owner-only permissions. The panel removes the key on clean shutdown. Any process running as the same user could access this key. A process with that access could impersonate a stopped panel. Keep the terminal approval path on shared or untrusted machines.
