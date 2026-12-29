#!/usr/bin/env python3
"""List open GitHub pull requests connected to this conversation."""

import argparse
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

OWNER = r"[A-Za-z0-9][A-Za-z0-9-]*"
REPO = r"[A-Za-z0-9_.-]+"
URL = re.compile(rf"https://github\.com/({OWNER})/({REPO})/pull/([1-9]\d*)\b")
SHORT = re.compile(rf"(?:({OWNER})/)?({REPO})#([1-9]\d*)")
CREATE = re.compile(r"(?:^|[;&|\n(])\s*gh\s+pr\s+create\b")
QUERY = """
query($owner:String!, $repo:String!, $number:Int!) {
 viewer {login}
 repository(owner:$owner, name:$repo) {
  defaultBranchRef {name}
  pullRequest(number:$number) {
   title state url createdAt isDraft baseRefName headRefName headRefOid
   headRepository {nameWithOwner}
   mergeable reviewDecision
   reviews(last:100) {
    pageInfo {hasPreviousPage}
    nodes {author {login} body state submittedAt commit {oid}
           comments(first:50) {nodes {replyTo {id}}}}
   }
  }
 }
}"""


def gh(*args):
    response = subprocess.run(
        ["gh", "api", "--hostname", "github.com", *args],
        check=False,
        text=True,
        capture_output=True,
        timeout=35,
    )
    if response.returncode:
        raise RuntimeError(response.stderr.strip() or "GitHub API failed")
    return json.loads(response.stdout)


def parse(value, owner):
    match = URL.fullmatch(
        value.split("?")[0].split("#")[0].removesuffix("/changes").rstrip("/")
    )
    match = match or SHORT.fullmatch(value)
    if not match or match[2] in (".", ".."):
        raise ValueError(f"Invalid PR reference {value!r}")
    org = match[1] or owner
    if not org or not re.fullmatch(OWNER, org):
        raise ValueError("Use owner/repo#N or set --owner for short names")
    return f"{org}/{match[2]}#{match[3]}"


def discover(log, owner, links=None):
    """Follow PR creation receipts and explicit selections. Ignore incidental links."""
    pending = set()
    with log.open(errors="replace") as lines:
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            attachment = entry.get("attachment")
            if (
                links is not None
                and isinstance(attachment, dict)
                and attachment.get("type") == "remote_session_change"
            ):
                links.update(
                    re.findall(
                        r"claude\.ai/code/(session_[a-zA-Z0-9]+)",
                        str(attachment.get("url")),
                    )
                )
            if entry.get("type") == "pr-link":
                yield from (m[0] for m in URL.finditer(entry.get("prUrl") or ""))
            if entry.get("type") == "derived-from":
                for parent in entry.get("sessions", []):
                    if parent.get("via") in {"resume", "compact", "fork"}:
                        yield ("parent", parent.get("id"))
            message = entry.get("message") or {}
            blocks = message.get("content") if isinstance(message, dict) else None
            if isinstance(blocks, str):
                for selection in re.findall(
                    r"<command-name>/prs</command-name>.*?<command-args>(.*?)</command-args>",
                    blocks,
                    re.DOTALL,
                ):
                    for word in selection.split():
                        if SHORT.fullmatch(word) or URL.match(word):
                            try:
                                yield parse(word, owner)
                            except ValueError as error:
                                print(
                                    f"Skipped previous selection: {error}",
                                    file=sys.stderr,
                                )
            for block in blocks if isinstance(blocks, list) else ():
                if block.get("type") == "tool_use" and CREATE.search(
                    str(block.get("input", {}).get("command"))
                ):
                    pending.add(block.get("id"))
                if (
                    block.get("type") == "tool_result"
                    and not block.get("is_error")
                    and block.get("tool_use_id") in pending
                ):
                    yield from (m[0] for m in URL.finditer(str(block.get("content"))))
            payload = entry.get("payload") or {}
            if not isinstance(payload, dict):
                continue
            if (
                payload.get("type") == "function_call"
                and payload.get("name") == "exec_command"
            ):
                try:
                    if CREATE.search(json.loads(payload["arguments"])["cmd"]):
                        pending.add(payload["call_id"])
                except (ValueError, KeyError, TypeError):
                    continue
            if (
                payload.get("type") == "function_call_output"
                and payload.get("call_id") in pending
            ):
                yield from (m[0] for m in URL.finditer(str(payload.get("output"))))
            if payload.get("role") == "assistant" and payload.get("type") == "message":
                yield from (m[0] for m in URL.finditer(str(payload.get("content"))))


def session_refs(sid, owner, codex=False, search_links=False):
    root = (
        Path(os.getenv("CODEX_HOME") or Path.home() / ".codex") / "sessions"
        if codex
        else Path(os.getenv("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        / "projects"
    )
    links = set() if search_links else None
    seen = set()
    todo = [sid]
    while todo:
        key = todo.pop()
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", key):
            raise ValueError("Invalid session ID")
        if key in seen:
            continue
        seen.add(key)
        logs = list(
            root.glob(f"*/*/*/rollout-*-{key}.jsonl" if codex else f"*/{key}.jsonl")
        )
        if len(logs) != 1:
            print(
                f"Warning: expected one transcript for {key}. Pass explicit PRs.",
                file=sys.stderr,
            )
            continue
        if not codex:
            logs.extend(logs[0].with_suffix("").glob("subagents/**/*.jsonl"))
        for path in logs:
            for item in discover(path, owner, links):
                if isinstance(item, tuple):
                    todo.append(item[1])
                else:
                    yield item
    for token in sorted(links or []):
        query = quote(f'is:pr author:@me in:body "{token}"')
        try:
            results = gh(f"search/issues?per_page=100&q={query}")
            for entry in results["items"]:
                if token in (entry.get("body") or ""):
                    yield entry["html_url"]
        except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired, KeyError):
            print(
                "Session link search failed. Results may be partial.", file=sys.stderr
            )


def load(ref):
    slug, number = ref.split("#")
    org, repo = slug.split("/")
    response = gh(
        "graphql",
        "-f",
        "query=" + QUERY,
        "-f",
        "owner=" + org,
        "-f",
        "repo=" + repo,
        "-F",
        "number=" + number,
    )
    data = response["data"]
    login = data["viewer"]["login"]
    container = data["repository"]
    if not container or not container["pullRequest"]:
        raise ValueError("Unavailable PR")
    pr = container["pullRequest"]
    mine = [
        r for r in pr["reviews"]["nodes"] if (r["author"] or {}).get("login") == login
    ]
    feedback = [
        r
        for r in mine
        if r["submittedAt"]
        and (
            r["body"].strip()
            or r["state"] in {"APPROVED", "CHANGES_REQUESTED"}
            or any(c["replyTo"] is None for c in r["comments"]["nodes"])
        )
    ]
    pr.update(
        ref=ref,
        slug=slug,
        default=(container["defaultBranchRef"] or {}).get("name"),
        feedback=max(feedback, key=lambda r: r["submittedAt"], default=None),
        pending=any(r["state"] == "PENDING" for r in mine),
    )
    return pr


def date(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def edits(result):
    files = result.get("files", [])
    if not files or len(files) >= 300 or any(not f.get("patch") for f in files):
        return None
    return {
        (f["filename"], f.get("previous_filename"), f["status"]): [
            line for line in f["patch"].splitlines() if line.startswith(("+", "-"))
        ]
        for f in files
    }


def change(pr, latest):
    if latest is None:
        return 1, "No review found"
    own = pr["feedback"]
    before = None
    if own and latest - date(own["submittedAt"]) <= timedelta(hours=1):
        before = (own.get("commit") or {}).get("oid")
    elif date(pr["createdAt"]) > latest:
        return 1, "New"
    elif pr["headRepository"]:
        branch = quote("refs/heads/" + pr["headRefName"], safe="")
        repo = pr["headRepository"]["nameWithOwner"]
        history = gh(f"repos/{repo}/activity?ref={branch}&per_page=100")
        pushes = [
            a
            for a in history
            if date(a["timestamp"]) <= latest
            and a["activity_type"] in ("push", "force_push", "branch_creation")
        ]
        if pushes:
            before = max(pushes, key=lambda a: a["timestamp"])["after"]
    if not before:
        return 0, "Unknown baseline"
    head = pr["headRefOid"]
    if before == head:
        return 2, "Unchanged"
    link = f"https://github.com/{pr['slug']}/compare/{before}...{head}"
    comparison = gh(f"repos/{pr['slug']}/compare/{before}...{head}")
    ahead = comparison.get("ahead_by", 0)
    label = f"+{ahead} commit" + ("s" if ahead != 1 else "")
    if comparison["status"] != "ahead":
        label = "Rewritten history"
    if comparison["status"] != "ahead" or any(
        len(c["parents"]) > 1 for c in comparison.get("commits", [])
    ):
        base = quote(pr["baseRefName"], safe="")
        prior, now = [
            edits(gh(f"repos/{pr['slug']}/compare/{base}...{tip}"))
            for tip in (before, head)
        ]
        if prior and prior == now:
            return 2, f"[Same edits, new history]({link})"
    return 0, f"[{label}]({link})"


def escape(s):
    return " ".join(s.split()).replace("|", "\\|").replace("<", "&lt;")


def automated(pr, reviews):
    entry = reviews.get(pr["ref"].lower())
    if not isinstance(entry, dict):
        return "", False
    if entry.get("head") != pr["headRefOid"]:
        return "Stale", False
    state = entry.get("status")
    if state not in ("fix", "decision", "pending", "reviewed", "failed"):
        return "Unknown", False
    return {"fix": "Fix required", "decision": "Decision needed"}.get(
        state, state.title()
    ), state in ("fix", "decision", "failed")


def row(pr, latest, reviews=None):
    try:
        order, status = change(pr, latest)
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired, KeyError):
        order, status = 0, "Unknown (comparison unavailable)"
    if pr["pending"]:
        status += " · **unsubmitted review**"
    if pr["reviews"]["pageInfo"]["hasPreviousPage"]:
        status += " · last 100 reviews"
    current = [
        r
        for r in pr["reviews"]["nodes"]
        if (r.get("commit") or {}).get("oid") == pr["headRefOid"] and r["submittedAt"]
    ]
    summary = (pr["reviewDecision"] or "—").replace("_", " ").title()
    head_states = {r["state"] for r in current}
    urgent = (
        "CHANGES_REQUESTED" in head_states
        or pr["reviewDecision"] == "CHANGES_REQUESTED"
    )
    if not current:
        summary += " (no review on head)"
    elif summary == "—":
        summary = current[-1]["state"].replace("_", " ").title()
    automation, priority = automated(pr, reviews or {})
    if automation:
        summary += " · " + automation
        urgent |= priority
    notes = ["Draft"] if pr["isDraft"] else []
    notes.append(
        {"MERGEABLE": "No conflicts", "CONFLICTING": "**Conflicts**"}.get(
            pr["mergeable"], "Unknown"
        )
    )
    if pr["baseRefName"] != pr["default"]:
        notes.append("base " + escape(pr["baseRefName"]))
    title = escape(pr["title"])
    if len(title) > 72:
        title = title[:69] + "…"
    cells = [f"[{pr['ref']}]({pr['url']})", title, status, summary, " · ".join(notes)]
    return order, not urgent, "| " + " | ".join(cells) + " |"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prs", nargs="*")
    parser.add_argument(
        "--search-links",
        action="store_true",
        help="search your GitHub PR bodies for Claude session identifiers",
    )
    parser.add_argument(
        "--reviews", type=Path, help="optional local review status JSON"
    )
    parser.add_argument("--owner", default=os.getenv("PR_OWNER"))
    session = parser.add_mutually_exclusive_group()
    session.add_argument("--session")
    session.add_argument("--codex-session")
    session.add_argument("--only", action="store_true")
    args = parser.parse_args()
    sid = args.session or args.codex_session or os.getenv("CLAUDE_CODE_SESSION_ID")
    codex = bool(args.codex_session or not sid)
    sid = sid or os.getenv("CODEX_THREAD_ID")
    reviews = {}
    if args.reviews:
        data = json.loads(args.reviews.read_text())
        if not isinstance(data, dict):
            raise ValueError("Expected an object of PR review statuses")
        reviews = {k.lower(): v for k, v in data.items()}
    refs = list(args.prs)
    if sid and not args.only:
        refs.extend(session_refs(sid, args.owner, codex, args.search_links))
    if not refs:
        sys.exit("No PRs identified. Pass owner/repo#N or a GitHub PR URL.")
    unique = {parse(r, args.owner).lower(): parse(r, args.owner) for r in refs}
    loaded = []
    failures = 0
    with ThreadPoolExecutor(5) as pool:
        jobs = {r: pool.submit(load, r) for r in unique.values()}
        for ref, job in jobs.items():
            try:
                loaded.append(job.result())
            except (
                RuntimeError,
                ValueError,
                OSError,
                subprocess.TimeoutExpired,
                KeyError,
            ) as error:
                failures += 1
                print(f"{ref} unavailable: {error}", file=sys.stderr)
        latest = max(
            (date(p["feedback"]["submittedAt"]) for p in loaded if p["feedback"]),
            default=None,
        )
        opened = [p for p in loaded if p["state"] == "OPEN"]
        if opened:
            print("| PR | Title | Since your review | Review | Merge |")
            print("|---|---|---|---|---|")
            for _, _, line in sorted(
                pool.map(lambda p: row(p, latest, reviews), opened)
            ):
                print(line)
        else:
            print("No open PRs among the results.")
        if latest:
            print(f"\nLatest feedback {latest.isoformat()}.")
        print(f"{len(loaded) - len(opened)} closed or merged, {failures} unavailable.")
    return int(bool(failures))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
