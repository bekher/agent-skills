---
name: adversarial-review
description: Run a requested independent adversarial review of a PR, branch, diff or local changes. Claude Code calls Codex and Codex calls Claude Code. Default to three fresh rounds with an optional fix loop.
---

# Adversarial review

Use only for an explicit cross-model review request. Never recurse from a worker. This sends the supplied material to the other model using the user's signed-in CLI. Confirm the material is in scope for that provider. Stop if its use is restricted or the requested reviewer is unavailable. Existing Claude sessions belong to the separate handoff workflow.

## Prepare the evidence

Work in a private temporary directory outside the checkout. Write a UTF-8 patch and context file. Include intent, pinned endpoints, constraints, relevant callers, test results and exclusions. Inspect the actual bytes before sending. Keep credentials, env files, private payloads, unrelated changes and transcript history out. Do not run code from the proposed change.

- For PRs resolve the base repository and verify base and head OIDs with GitHub. Fetch the PR head from the base repository, including for forks. Check its OID. Use the merge base and head for the diff. For a requested range use the specified endpoints.
- For committed work use `git diff --no-ext-diff --no-textconv BASE HEAD`. For local work use `git diff --no-ext-diff --no-textconv HEAD` or the requested staged or unstaged view. Check `git ls-files --others --exclude-standard` separately. Add in-scope new files with `git diff --no-index --no-ext-diff --no-textconv -- /dev/null PATH` (exit 1 means different).
- Label each repository in a combined patch. Preserve raw supplied patches without applying them. Explain missing binary content or unavailable context.

## Run the loop

Resolve `scripts/review.py` relative to this skill. The **host** is the app handling the user's request. In Claude Code use `--from claude` to launch Codex. In Codex use `--from codex` to launch a new Claude print process. Never resume or message an existing conversation.

```sh
python3 -I "$SKILL/scripts/review.py" --from "$HOST_APP" --patch "$DIR/change.patch" --context "$DIR/context.md" --out "$DIR/reviews"
```

Substitute the actual host and paths. Run three passes by default. Honor explicit counts with `--rounds N`, including 1 for a single pass. Wait for the same process. A failed invocation or unreadable report is incomplete. Diagnose before resuming with the same arguments and directory.

**Review only** is the default. Leave the code untouched. Each pass gets the complete patch, prior reports and a different focus.

**When asked to fix and re-review**, add `--step` from the first invocation. Between rounds independently reproduce findings, make only authorized fixes, rerun affected checks and update the complete patch and context. Record each disposition and its evidence in the context. Continue with the same report directory and total budget. Stop at the cap. Do not silently extend the loop or call unreviewed edits verified.

Recheck the actual target and diff against the final snapshot. If they moved, mark the results stale. Reconcile findings from every report, including disputes and unresolved gaps. Give severity, location, trigger, impact, suggested fix, rounds used and the report path. Never treat successful execution as approval. Do not post, merge or deploy.
