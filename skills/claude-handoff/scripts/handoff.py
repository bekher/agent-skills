"""Look up one running Claude Code session. Only --send can dispatch a message."""

import argparse
import json
import os
import re
import stat
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()


def trusted(path, kind=stat.S_ISREG):
    info = path.lstat()
    if not kind(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise ValueError("Untrusted session metadata.")
    return info


def verify_transcript(transcript, sid, name, expected, expected_pr):
    fields = {
        "agent-name": "agentName",
        "custom-title": "customTitle",
        "ai-title": "aiTitle",
        "pr-link": "prUrl",
        "bridge-session": "bridgeSessionId",
    }
    markers = tuple(f'"{key}"'.encode() for key in fields)
    latest = {}
    with transcript.open("rb") as stream:
        for line in stream:
            if not any(marker in line for marker in markers):
                continue
            event = json.loads(line)
            if not isinstance(event, dict):
                continue
            field = fields.get(event.get("type"))
            if field:
                if event.get("sessionId") != sid:
                    raise ValueError("Transcript identity mismatch.")
                latest[field] = event.get(field)

    if expected_pr is not None:
        if not re.fullmatch(
            r"https://github\.com/[A-Za-z0-9-]+/[\w.-]+/pull/[1-9][0-9]*",
            expected_pr,
            re.ASCII,
        ):
            raise ValueError("Provide the canonical GitHub pull request URL.")
        if latest.get("prUrl") != expected_pr:
            raise ValueError(
                "Transcript PR differs from independent reference or is missing."
            )

    # An automatic title must never override a conflicting explicit name.
    explicit = [latest[k] for k in ("agentName", "customTitle") if k in latest]
    if explicit:
        if any(value != name for value in explicit):
            raise ValueError("Transcript name mismatch.")
        return
    if latest.get("aiTitle") != name:
        raise ValueError("Transcript name mismatch.")
    if expected is None or expected_pr is None:
        raise ValueError(
            "Automatic titles require both --expected-bridge and --expected-pr."
        )
    # Some transcripts use cse_ for the same session_ ID. Only the transcript
    # may use this alias. The local record must match the independent pin exactly.
    if "bridgeSessionId" in latest:
        suffix = expected.split("_", 1)[1]
        if latest["bridgeSessionId"] not in ("session_" + suffix, "cse_" + suffix):
            raise ValueError("Transcript bridge differs from independent reference.")


def resolve(name, expected=None, *, expected_pr=None, lookup_only=False):
    if not name.strip():
        raise ValueError("Provide an exact session name.")
    trusted(ROOT, stat.S_ISDIR)
    trusted(ROOT / "sessions", stat.S_ISDIR)
    records = []
    for path in (ROOT / "sessions").glob("[0-9]*.json"):
        try:
            trusted(path)
            r = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        if not isinstance(r, dict):
            raise TypeError("Invalid session record.")
        records.append((path, r))
    matches = [(p, r) for p, r in records if r.get("name") == name]
    if len(matches) != 1:
        raise ValueError("Need exactly one record with this exact name.")
    path, record = matches[0]
    pid = record.get("pid")
    if type(pid) is not int or pid <= 1 or str(pid) != path.stem:
        raise ValueError("Invalid PID in matching record.")
    sid = record.get("sessionId")
    bridge = record.get("bridgeSessionId")
    if not isinstance(sid, str) or str(uuid.UUID(sid)) != sid:
        raise ValueError("Invalid local session ID.")
    if not isinstance(bridge, str) or not re.fullmatch(
        r"(?:session_|cse_)[a-zA-Z0-9]+", bridge
    ):
        raise ValueError("Missing or invalid session ID or bridge.")
    if expected is not None and bridge != expected:
        raise ValueError("Bridge differs from independent reference.")
    if any(
        p != path and (r.get("sessionId") == sid or r.get("bridgeSessionId") == bridge)
        for p, r in records
    ):
        raise ValueError("Ambiguous session or bridge.")
    projects = ROOT / "projects"
    trusted(projects, stat.S_ISDIR)
    paths = list(projects.glob("*/" + sid + ".jsonl"))
    if len(paths) != 1:
        raise ValueError("Need one matching transcript.")
    transcript = paths[0]
    trusted(transcript.parent, stat.S_ISDIR)
    info = trusted(transcript)
    verify_transcript(transcript, sid, name, expected, expected_pr)
    verification = "independently pinned bridge"
    if expected is None:
        result = subprocess.run(
            ["claude", "agents", "--json"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        agents = json.loads(result.stdout)
        if not isinstance(agents, list) or not all(
            isinstance(row, dict) for row in agents
        ):
            raise ValueError("Unexpected Claude session listing.")
        active = [
            row
            for row in agents
            if row.get("sessionId") == sid or row.get("name") == name
        ]
        if not active and lookup_only:
            verification = "local records only, activity unconfirmed, independent bridge required to send"
        elif len(active) != 1 or any(
            record.get(key) is None or active[0].get(key) != record[key]
            for key in ("sessionId", "name", "cwd", "kind", "startedAt")
        ):
            raise ValueError(
                "Cannot confirm active session. Need an independently known bridge ID."
            )
        else:
            verification = "matched Claude active session list"
    if expected_pr is not None:
        verification += ", verified transcript PR"
    identity = (
        pid,
        record.get("procStart"),
        record.get("startedAt"),
        sid,
        bridge,
        transcript,
        info.st_dev,
        info.st_ino,
    )
    return record, transcript, identity, verification


def received(path, offset, message):
    with path.open("rb") as stream:
        stream.seek(offset)
        for line in stream:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict) or event.get("type") != "user":
                continue
            payload = event.get("message")
            content = payload.get("content") if isinstance(payload, dict) else None
            wrapped = "Another Claude session sent a message:\n" + message
            if isinstance(content, str) and (
                content.strip() in (message, wrapped)
                or content.startswith(wrapped + "\n")
            ):
                return True
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument(
        "--expected-bridge", help="Session ID from an independent trusted source"
    )
    parser.add_argument(
        "--expected-pr",
        help="Canonical GitHub PR URL from an independent trusted source",
    )
    parser.add_argument(
        "--send", action="store_true", help="read one message from stdin"
    )
    args = parser.parse_args()
    message = sys.stdin.read().strip() if args.send else ""
    if args.send and (not message or "\0" in message):
        raise ValueError("Supply a nonempty text message on stdin.")
    target, path, identity, verification = resolve(
        args.name,
        args.expected_bridge,
        expected_pr=args.expected_pr,
        lookup_only=not args.send,
    )
    bridge = target["bridgeSessionId"]
    print(f"{args.name!r} ({verification}) https://claude.ai/code/{bridge}", flush=True)
    if not args.send:
        return 0
    offset = path.stat().st_size
    _, _, current, _ = resolve(
        args.name, args.expected_bridge, expected_pr=args.expected_pr
    )
    if current != identity:
        raise ValueError("Session changed before delivery.")
    try:
        result = subprocess.run(
            ["claude", "-p", "--cloud", bridge],
            check=False,
            input=message,
            capture_output=True,
            text=True,
            timeout=45,
        )
        if path:
            for _ in range(16):
                try:
                    confirmed = received(path, offset, message)
                except OSError:
                    break
                if confirmed:
                    print("Confirmed receipt in the running session transcript.")
                    return 0
                time.sleep(0.5)
        if (
            result.returncode == 0
            and bridge in result.stdout
            and "Sent to cloud session" in result.stdout
        ):
            print("CLI accepted the message. Local receipt unconfirmed. Do not resend.")
            return 0
        if "sign-in" in result.stderr:
            print("Claude CLI reported a sign-in problem.", file=sys.stderr)
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyboardInterrupt):
        pass
    print("Delivery unconfirmed. Check the session before any retry.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        sys.exit(f"No message sent. {exc}")
