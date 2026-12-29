"""Local fixtures only. No real Claude process or network calls."""

import importlib.util
import json
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

script = (
    Path(__file__).resolve().parents[1] / "skills/claude-handoff/scripts/handoff.py"
)
spec = importlib.util.spec_from_file_location("handoff", script)
handoff = importlib.util.module_from_spec(spec)
spec.loader.exec_module(handoff)


class LookupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        with_root = patch.object(handoff, "ROOT", root)
        with_root.start()
        self.addCleanup(with_root.stop)
        self.record = {
            "pid": 123,
            "name": "review",
            "sessionId": str(uuid.uuid4()),
            "bridgeSessionId": "session_Test",
            "cwd": "/project",
            "startedAt": 12345,
            "kind": "interactive",
        }
        self.path = root / "sessions/123.json"
        self.path.parent.mkdir()
        self.path.write_text(json.dumps(self.record))
        self.log = root / "projects/example" / (self.record["sessionId"] + ".jsonl")
        self.log.parent.mkdir(parents=True)
        self.log.write_text(
            json.dumps(
                {
                    "type": "agent-name",
                    "agentName": "review",
                    "sessionId": self.record["sessionId"],
                }
            )
            + "\n"
        )
        mock = patch.object(subprocess, "run")
        self.run = mock.start()
        self.addCleanup(mock.stop)
        self.run.return_value.stdout = "[]"

    def test_pinned(self):
        self.assertEqual(handoff.resolve("review", "session_Test")[0], self.record)
        self.run.assert_not_called()

    def test_wrong_pin_or_partial_name(self):
        for name, pin in [("rev", "session_Test"), ("review", "session_Wrong")]:
            with self.assertRaises(ValueError):
                handoff.resolve(name, pin)

    def test_unlisted_lookup_only(self):
        self.assertIn(
            "activity unconfirmed", handoff.resolve("review", lookup_only=True)[3]
        )
        with self.assertRaises(ValueError):
            handoff.resolve("review")
        for call in self.run.call_args_list:
            self.assertEqual(call[0][0], ["claude", "agents", "--json"])

    def test_active_and_conflicting(self):
        self.run.return_value.stdout = json.dumps([self.record])
        self.assertEqual(handoff.resolve("review")[0], self.record)
        self.run.return_value.stdout = json.dumps([dict(self.record, startedAt=999)])
        with self.assertRaises(ValueError):
            handoff.resolve("review", lookup_only=True)

    def test_stale_transcript(self):
        self.log.write_text(self.log.read_text().replace("review", "other"))
        with self.assertRaises(ValueError):
            handoff.resolve("review", "session_Test")

    def test_ambiguous(self):
        self.path.with_name("124.json").write_text(
            json.dumps(dict(self.record, pid=124))
        )
        with self.assertRaises(ValueError):
            handoff.resolve("review", "session_Test")

    def test_untrusted_metadata(self):
        self.path.chmod(0o666)
        with self.assertRaises(ValueError):
            handoff.resolve("review", "session_Test")

    def test_auto_title_requires_independent_pr_and_bridge(self):
        link = "https://github.com/example/project/pull/42"
        events = [
            {"type": "ai-title", "aiTitle": "review"},
            {"type": "pr-link", "prUrl": link},
            {"type": "bridge-session", "bridgeSessionId": "cse_Test"},
        ]
        self.log.write_text(
            "\n".join(
                json.dumps(dict(e, sessionId=self.record["sessionId"])) for e in events
            )
        )
        for pin, pr in [
            (None, link),
            ("session_Test", None),
            ("session_Test", link + "0"),
        ]:
            with self.assertRaises(ValueError):
                handoff.resolve("review", pin, expected_pr=pr)
        self.assertEqual(
            handoff.resolve("review", "session_Test", expected_pr=link)[0], self.record
        )
        self.run.assert_not_called()

    def test_delivery_evidence(self):
        offset = self.log.stat().st_size
        with self.log.open("a") as log:
            print(
                json.dumps(
                    {"type": "assistant", "message": {"content": "please review"}}
                ),
                file=log,
            )
        self.assertFalse(handoff.received(self.log, offset, "please review"))
        with self.log.open("a") as log:
            print(
                json.dumps({"type": "user", "message": {"content": "please review"}}),
                file=log,
            )
        self.assertTrue(handoff.received(self.log, offset, "please review"))
        self.assertFalse(
            handoff.received(self.log, self.log.stat().st_size, "please review")
        )
