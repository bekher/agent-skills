"""Run the actual hook against an isolated operator home and fake dispatch strings."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "skills/deploy-prod/scripts/prod-deploy-approve"


class Gate(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.plan = self.home / "release.json"
        self.plan.write_bytes((ROOT / "examples/release.example.json").read_bytes())
        self.grant = self.home / ".config/agent-skills/approved-release.json"
        self.cmd, self.digest = self.cli("--preview", "--plan", self.plan).splitlines()
        self.digest = self.digest.split()[1]

    def cli(self, *args, data="", ok=True):
        result = subprocess.run(
            [sys.executable, "-I", TOOL, *args],
            text=True,
            input=data,
            capture_output=True,
            check=False,
            env={**os.environ, "HOME": str(self.home)},
        )
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return result.stdout

    def decision(self, cmd):
        output = self.cli(
            "--hook",
            data=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}),
        )
        return (
            json.loads(output)["hookSpecificOutput"]["permissionDecision"]
            if output
            else None
        )

    def approve(self):
        self.cli("10", "--plan", self.plan, "--expect", self.digest)

    def test_release(self):
        self.assertFalse(self.grant.exists())
        self.assertEqual(self.decision(self.cmd), "deny")
        self.approve()
        self.assertEqual(self.decision(self.cmd), "allow")
        self.assertEqual(
            self.decision("gh run watch 23 --repo example/service"), "allow"
        )
        self.assertIsNone(self.decision("gh run watch 23 --repo example/other"))
        self.assertIsNone(self.decision("git status"))
        self.cli("--revoke")
        self.assertEqual(self.decision(self.cmd), "deny")

    def test_scope(self):
        self.approve()
        for cmd in [
            self.cmd + " && echo other",
            "echo hi; " + self.cmd,
            self.cmd + "\n",
            self.cmd + " >file",
            self.cmd.replace("main", "topic"),
            self.cmd[:-1] + "a",
            self.cmd.replace("service", "other"),
            "prod-deploy-approve 90",
            "gh api /repos/example/service/actions/workflows/123/dispatches",
        ]:
            self.assertEqual(self.decision(cmd), "deny", cmd)

    def test_corruption_and_expiry(self):
        self.approve()
        data = json.loads(self.grant.read_text())
        data.update(start=1, end=61)
        self.grant.write_text(json.dumps(data))
        self.assertEqual(self.decision(self.cmd), "deny")
        self.grant.write_text("{")
        self.assertEqual(self.decision(self.cmd), "deny")
        self.assertIn('"deny"', self.cli("--hook", data="{}"))

    def test_modified_preview(self):
        self.plan.write_text(self.plan.read_text().replace("main", "topic"))
        self.cli("--plan", self.plan, "--expect", self.digest, ok=False)
        self.assertFalse(self.grant.exists())

    def test_bad_input(self):
        original = self.plan.read_text()
        for replacement in ["$(echo bad)", "line;two", "a b", "../oops"]:
            self.plan.write_text(original.replace("main", replacement))
            self.cli("--plan", self.plan, ok=False)
        self.plan.write_text(original.replace("01234567", ""))
        self.cli("--plan", self.plan, ok=False)
        self.plan.write_text(original)
        for minutes in ["0", "-3", "1441"]:
            self.cli(minutes, "--plan", self.plan, ok=False)
        self.assertFalse(self.grant.exists())
