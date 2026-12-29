"""Exercise both worker protocols through stand-in executables."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAKE = """
import json,os,sys
from pathlib import Path
prompt = sys.stdin.read()
name = Path(sys.argv[0]).name
with open(os.environ["LOG"],"a") as log:
    print(json.dumps([name,sys.argv[1:],prompt]),file=log)
mode=os.environ["MODE"]
if mode=="failure":sys.exit(7)
if mode=="move": Path(os.environ["PATCH"]).write_text("changed")
report=json.dumps({"summary":"review complete","findings":[],"gaps":[]})
if mode=="malformed":report="{}"
if name=="claude":
    print(json.dumps({"subtype":"success","is_error":mode=="error","result":report}))
else:
    Path(sys.argv[sys.argv.index("--output-last-message")+1]).write_text(report)
"""


class Reviews(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.log = self.base / "calls"
        self.patch = self.base / "test.diff"
        self.patch.write_text("+hello")
        for name in ["codex", "claude"]:
            exe = self.base / name
            exe.write_text("#!" + sys.executable + "\n" + FAKE)
            exe.chmod(0o700)

    def run_review(self, host, *flags, mode="ok", ok=True):
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                ROOT / "skills/adversarial-review/scripts/review.py",
                "--from",
                host,
                "--patch",
                self.patch,
                "--out",
                self.base / "reports",
                *flags,
            ],
            env={
                **os.environ,
                "PATH": str(self.base),
                "MODE": mode,
                "LOG": str(self.log),
                "PATCH": str(self.patch),
            },
            capture_output=True,
            check=False,
            text=True,
        )
        self.assertEqual(result.returncode == 0, ok, result.stderr)

    def calls(self):
        return list(map(json.loads, self.log.read_text().splitlines()))

    def test_claude_to_codex(self):
        self.run_review("claude")
        self.run_review("claude")
        calls = self.calls()
        self.assertEqual([c[0] for c in calls], ["codex"] * 3)
        self.assertIn("read-only", calls[0][1])
        self.assertIn("review complete", calls[1][2])
        self.patch.write_text("+new")
        self.run_review("claude", ok=False)

    def test_codex_to_claude(self):
        self.run_review("codex", "--rounds", "1")
        [(name, args, _)] = self.calls()
        self.assertEqual(name, "claude")
        self.assertEqual(args[args.index("--tools") + 1], "")
        self.assertNotIn("--resume", args)
        self.assertNotIn("--cloud", args)

    def test_step(self):
        self.run_review("codex", "--step")
        self.assertEqual(len(self.calls()), 1)
        self.patch.write_text("+revised")
        self.run_review("codex", "--step")
        self.assertIn("+revised", self.calls()[1][2])
        self.run_review("codex", "--step", "--rounds", "4", ok=False)
        self.assertEqual(len(self.calls()), 2)

    def test_failure_does_not_spend_round(self):
        for mode in ("failure", "error", "malformed", "move"):
            self.run_review("codex", mode=mode, ok=False)
            self.assertFalse((self.base / "reports/round-1.json").exists())
        self.run_review("codex")
        self.assertIn("Round 1/3", self.calls()[-3][2])
