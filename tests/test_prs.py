import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

path = Path(__file__).resolve().parents[1] / "skills/prs/scripts/thread-prs.py"
spec = importlib.util.spec_from_file_location("prs", path)
prs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prs)
URL = "https://github.com/example/web/pull/7"
NOW = "2026-03-01T00:00:00Z"


class PullRequests(unittest.TestCase):
    def test_owner(self):
        for ref in [URL + "/changes", "example/web#7", "web#7"]:
            self.assertEqual(prs.parse(ref, "example"), "example/web#7")
        for ref in ["web#7", "../web#7", "../..#1", "example/web#1;echo"]:
            with self.assertRaises(ValueError):
                prs.parse(ref, None)

    def test_session(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, CLAUDE_CONFIG_DIR=tmp),
        ):
            base = Path(tmp) / "projects/sample"
            base.mkdir(parents=True)
            records = [
                {
                    "type": "derived-from",
                    "sessions": [
                        {"via": "fork", "id": "parent"},
                        {"via": "clear", "id": "ignore"},
                    ],
                },
                {"message": {"content": URL + "0"}},
                {
                    "message": {
                        "content": [
                            {
                                "type": "tool_use",
                                "input": {"command": "gh pr create"},
                                "id": "a",
                            }
                        ]
                    }
                },
                {
                    "message": {
                        "content": [
                            {"type": "tool_result", "tool_use_id": "a", "content": URL}
                        ]
                    }
                },
                {
                    "attachment": {
                        "type": "remote_session_change",
                        "url": "https://claude.ai/code/session_ABC",
                    }
                },
            ]
            (base / "thread.jsonl").write_text("\n".join(map(json.dumps, records)))
            for key, n in [("parent", "1"), ("ignore", "2")]:
                (base / f"{key}.jsonl").write_text(
                    json.dumps({"type": "pr-link", "prUrl": URL + n})
                )
            with patch.object(prs, "gh") as api:
                self.assertEqual(
                    list(prs.session_refs("thread", None)), [URL, URL + "1"]
                )
                api.assert_not_called()
                api.return_value = {
                    "items": [{"html_url": URL + "3", "body": "session_ABC"}]
                }
                self.assertIn(
                    URL + "3", list(prs.session_refs("thread", None, search_links=True))
                )

    def test_codex(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, CODEX_HOME=tmp),
        ):
            base = Path(tmp) / "sessions/2026/01/01"
            base.mkdir(parents=True)
            (base / "rollout-date-abc.jsonl").write_text(
                json.dumps(
                    {
                        "payload": {
                            "type": "message",
                            "role": "assistant",
                            "content": [{"text": URL}],
                        }
                    }
                )
            )
            self.assertEqual(list(prs.session_refs("abc", None, True)), [URL])

    def test_replies(self):
        reply = {
            "author": {"login": "me"},
            "submittedAt": NOW,
            "state": "COMMENTED",
            "body": "",
            "comments": {"nodes": [{"replyTo": {"id": "prior"}}]},
        }
        pr = {"reviews": {"nodes": [reply]}}
        with patch.object(
            prs,
            "gh",
            return_value={
                "data": {
                    "viewer": {"login": "me"},
                    "repository": {
                        "pullRequest": pr,
                        "defaultBranchRef": {"name": "main"},
                    },
                }
            },
        ):
            self.assertIsNone(prs.load("example/web#7")["feedback"])
            reply["comments"]["nodes"][0]["replyTo"] = None
            self.assertEqual(prs.load("example/web#7")["feedback"], reply)

    def test_delta(self):
        pr = {
            "feedback": {"submittedAt": NOW, "commit": {"oid": "a"}},
            "headRefOid": "a",
            "slug": "example/web",
            "baseRefName": "main",
        }
        instant = prs.date(NOW)
        self.assertEqual(prs.change(pr, instant)[0], 2)
        pr["headRefOid"] = "b"
        with patch.object(prs, "gh", return_value={"status": "ahead", "ahead_by": 2}):
            self.assertIn("+2 commits", prs.change(pr, instant)[1])

        def diff(header):
            return {
                "files": [
                    {"filename": "a", "status": "modified", "patch": header + "\n+yes"}
                ]
            }

        with patch.object(
            prs,
            "gh",
            side_effect=[{"status": "diverged"}, diff("@@ -1"), diff("@@ -2")],
        ):
            self.assertEqual(prs.change(pr, instant)[0], 2)

    def test_review_sha(self):
        pr = {"ref": "example/web#7", "headRefOid": "b"}
        state = {"example/web#7": {"head": "a", "status": "fix"}}
        self.assertEqual(prs.automated(pr, state), ("Stale", False))
        state["example/web#7"]["head"] = "b"
        self.assertEqual(prs.automated(pr, state), ("Fix required", True))
