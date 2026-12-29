import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Install(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)

    def install(self, *args, ok=True):
        result = subprocess.run(
            [sys.executable, "-I", ROOT / "install.py", *args],
            capture_output=True,
            check=False,
            text=True,
            env={"HOME": str(self.home), "PATH": os.environ["PATH"]},
        )
        self.assertEqual(result.returncode == 0, ok, result.stderr)

    def test_fresh_home(self):
        self.install("both", "--dry-run")
        self.assertFalse(list(self.home.iterdir()))
        self.install("both")
        for directory in [".agents/skills", ".claude/skills"]:
            for name in ["prs", "adversarial-review"]:
                self.assertTrue((self.home / directory / name / "SKILL.md").is_file())
        self.assertTrue(
            (self.home / ".agents/skills/claude-handoff/SKILL.md").is_file()
        )
        self.assertFalse((self.home / ".claude/settings.json").exists())
        self.assertTrue(
            os.access(self.home / ".local/bin/prod-deploy-approve", os.X_OK)
        )
        self.install("both", ok=False)

    def test_protect_existing_tool(self):
        existing = self.home / ".local/bin/prod-deploy-approve"
        existing.parent.mkdir(parents=True)
        existing.write_text("private")
        self.install("both", ok=False)
        self.assertEqual(existing.read_text(), "private")
        self.assertFalse((self.home / ".claude").exists())
        self.install("both", "adversarial-review", "prs")
        self.assertTrue((self.home / ".claude/skills/prs/SKILL.md").exists())
