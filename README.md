# Agent skills

Four workflows for Claude Code and Codex. Each skill has its own instructions and Python helper. Install one or use them together.

| Workflow | Claude Code | Codex | What it does |
| --- | --- | --- | --- |
| [Thread PRs](skills/prs) | `/prs` | `$prs` | Show open pull requests, changes since your feedback, review status and conflicts. |
| [Adversarial review](skills/adversarial-review) | `/adversarial-review` | `$adversarial-review` | Ask the other model for three fresh review passes. Request fixes to work through them between rounds. |
| [Production approval](skills/deploy-prod) | `/deploy-prod` | — | Prepare a release plan. The operator authorizes specific GitHub Actions dispatches with `prod-deploy-approve`. |
| [Claude handoff](skills/claude-handoff) | — | `$claude-handoff` | Verify a running Claude Code session and send it a requested message over Remote Control. |

## Install

Use Python 3.10+ on macOS or Linux. Handoff targets macOS. The helpers use the standard library. GitHub features require an authenticated `gh` for github.com. Cross-model reviews need the other app's signed-in CLI on PATH.

```sh
git clone https://github.com/bekher/agent-skills.git
cd agent-skills
python3 install.py both --dry-run
python3 install.py both
```

Choose `claude`, `codex` or `both`. To install just the shared tools, run `python3 install.py both prs adversarial-review`. The installer copies skills into `~/.claude/skills` (or `$CLAUDE_CONFIG_DIR/skills`) and `~/.agents/skills`. It checks for conflicts before copying. Start a fresh session to pick up the skills. Project skills with the same names may take precedence.

Deployment also installs `~/.local/bin/prod-deploy-approve`. Add that directory to PATH. **The hook stays inactive until you configure it.** Only enable it where you want the dispatch restrictions below. To update, compare the installed copies with this checkout and replace the ones you want. To uninstall, remove the hook entry first, then the corresponding installed copies.

## Find pull requests

```text
/prs
/prs example/service#42 example/web#7
```

The helper reads the selected local thread and queries GitHub for PR metadata. Claude discovery follows creation receipts, linked PRs, earlier selections, subagents and continued threads. Codex discovery includes PR URLs in assistant messages, which can include PRs discussed in passing. Use `--only` for an exact list.

```sh
python3 skills/prs/scripts/thread-prs.py --only --owner example 'service#42' 'web#7'
```

- Pass `--session ID` for Claude or `--codex-session ID` for Codex when automatic discovery is unavailable. Set `PR_OWNER` for short names. Optional `--search-links` sends Claude session identifiers to GitHub to find your PRs that mention them.
- Your latest substantive review anchors a one-hour feedback round. The table compares each reviewed commit to its current head. For other PRs it looks up the branch at that time. It uses up to 100 reviews and 100 branch events. Missing history is marked unknown. “Same edits” compares added and removed lines after a merge or rebase, so check behavior if the surrounding code changed.
- The review column includes GitHub's decision. An optional `--reviews FILE` adds a local reviewer's status. Use a JSON object like `{"example/service#42":{"head":"FULL_HEAD_SHA","status":"fix"}}`. Valid statuses are `fix`, `decision`, `pending`, `reviewed` and `failed`. Old results are marked stale. Keep this file private.

## Ask the other model

```text
/adversarial-review the current branch against main
$adversarial-review the staged changes, fix confirmed issues and re-review for up to 3 rounds
```

Claude Code starts a fresh Codex process. Codex starts a fresh Claude process. Each pass gets the complete prepared diff, context and prior reports. The reviewer focuses on behavior, then failure modes, then verification. The default is three report-only passes. A fix request lets the coordinating agent make changes between passes. The runner itself never applies patches.

You can also run a prepared review directly. Inspect the patch before sending it. The other provider receives the supplied evidence and prior assessments. Each round uses your account and may incur charges.

```sh
# Run from a checkout of this repository with tracked edits.
dir=$(mktemp -d)
git diff --no-ext-diff --no-textconv HEAD > "$dir/change.patch"
# After inspecting the patch, ask Claude to review it from Codex.
python3 skills/adversarial-review/scripts/review.py --from codex \
  --patch "$dir/change.patch" --out "$dir/reports"
```

Use `--from claude` for a Codex reviewer, `--rounds 1` for one pass or `--context FILE` for additional evidence. Use `--step` to pause after each round. Refresh the patch and rerun the same command to continue. Keep reports in a private directory outside the checkout. The runner rejects oversized prompts, stale snapshots and malformed reports. A completed run can contain blockers. Review the findings before acting.

## Approve a release

1. Review [the hook configuration](examples/claude-settings.json). Merge its `PreToolUse` entry into your chosen Claude Code settings. Preserve other hooks. Use a version supporting [blocking hook failures](https://code.claude.com/docs/en/hooks#block-the-action-when-a-hook-fails). Restart Claude Code and check the hook is loaded. Use a trusted PATH and keep the installed executable outside the project.
2. Adapt [the example plan](examples/release.example.json) in a private file. Include one object per dispatch. Use your real repository, workflow filename, trusted workflow ref and input names. Supply a full lowercase commit SHA as an input. Verify that the workflow deploys that exact revision. The helper checks syntax and cannot verify workflow semantics. Keep secrets out.
3. Review the proposed commands and digest. Run the approval yourself in a terminal, or prefix the approval command with `!` in Claude Code.

```sh
prod-deploy-approve --preview --plan /path/to/release.json
prod-deploy-approve 90 --plan /path/to/release.json --expect DIGEST_FROM_PREVIEW
prod-deploy-approve --status
prod-deploy-approve --revoke
```

The shorthand `prod-deploy-approve 90` reads `~/.config/agent-skills/release.json`. The default window is 120 minutes, with a maximum of 24 hours. Approval replaces the previous grant. The operator can revoke it early. A grant stores the approved targets locally. Editing the source plan does not change it.

**Scope and limits.** The hook denies direct `gh workflow run` commands and matching API dispatch paths outside the plan, including unrelated workflow dispatches. During approval it allows only the exact rendered dispatch strings and simple `gh run view ID --repo OWNER/REPO` or `gh run watch ID --repo OWNER/REPO` commands for listed repositories. Other monitoring stays under normal permissions. Dispatches can repeat during the window. The hook cannot enforce order or distinguish sessions sharing the same account.

Use protected deployment environments and restricted credentials as the enforcement layer. A local command hook cannot cover every shell spelling, wrapper, API client or process with access to your files. Approval neither starts a deployment nor verifies its effects.

## Hand off to a running Claude session

Enable Remote Control in the target session. In Codex, ask `$claude-handoff` to look up its exact name or explicitly request delivery of a message. For example, “Send the session named release-check a request to summarize its test results.”

The [handoff helper](skills/claude-handoff/SKILL.md) checks local session metadata and transcript identity. Automatic titles also require independent bridge and PR references. It distinguishes confirmed receipt, CLI acknowledgement and uncertain delivery. Check the target before retrying. This skill builds on [the standalone handoff repo](https://github.com/bekher/claude-handoff).

## Test

```sh
python3 -m unittest discover -s tests -v
```

The tests use temporary homes, synthetic transcripts, simulated GitHub responses and stand-in reviewer executables. They do not contact models, dispatch workflows or send messages.
