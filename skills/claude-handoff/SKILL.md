---
name: claude-handoff
description: Look up a running local Claude Code session by exact name or send it a requested prompt, review, or follow-up through its existing Remote Control connection.
---

# Claude handoff

Use this skill's helper exclusively for Claude Code handoffs. Never use browser or desktop automation, a direct Claude CLI invocation, or a different delivery mechanism as a fallback. If verification or delivery fails, diagnose and report the blocker. Stop unless the user explicitly authorizes a different method. Permission to send a message alone does not authorize a fallback.

Use [scripts/handoff.py](scripts/handoff.py) from this skill's folder. The helper runs on the macOS host where the target Claude Code session is running. It needs read access to Claude Code's session metadata and transcript, plus the Claude CLI for active session listings. Sending also requires a signed-in Claude CLI on PATH and access to Anthropic's Remote Control service.

- For a lookup, run `python3 -I scripts/handoff.py -- 'exact session name'`. Use the helper's absolute path if running from another folder. Ask for the exact session name if it's unclear.
- If a user or previously verified PR independently identifies the target bridge, pass `--expected-bridge session_...` before `--` for both lookup and send. Never use a value learned from the local lookup as its own confirmation. A pinned match verifies identity only. A local-only lookup cannot authorize a send.
- For an automatically titled session, both `--expected-bridge` and `--expected-pr https://github.com/OWNER/REPO/pull/NUMBER` are required for lookup and send. Verify the PR and its Claude Code link independently. Use the canonical PR URL without `/changes`, query or fragment. If the user identifies the session by PR, you may read the exact name from the unique local session record matching that independently verified bridge. The helper rechecks the latest transcript title and PR link. Never use a locally discovered PR or bridge as its own proof.
- For a requested send, use the user's message or make the referenced material self-contained. Include relevant scope, repository, revision, and constraints. Omit credentials and unrelated chat. A request to draft or inspect authorizes only that action.
- Send once with `--send` and pass the message on stdin. For a shell heredoc, quote the delimiter and choose one that doesn't occur in the message.

```sh
python3 -I scripts/handoff.py --expected-bridge session_EXAMPLE --expected-pr https://github.com/example/repo/pull/42 -- 'Automatic session title'

python3 -I scripts/handoff.py --send -- 'example-session' <<'HANDOFF'
Please summarize the current test results.
HANDOFF
```

The helper only targets a verified existing bridge ID. If the running session lacks a bridge, ask the user to enable Remote Control there. If lookup fails or the CLI cannot authenticate, report the blocker. Keep the handoff scoped to the running session.

Report whether the transcript confirms receipt, only the CLI acknowledged the message, or delivery is uncertain. Session activity alone doesn't establish receipt or completion. After a queued or uncertain send, wait for verification before any retry. If asked to verify later, check the specific message in the target session's recent user entries.
