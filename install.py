#!/usr/bin/env python3
"""Copy selected skills to a user directory without overwriting local files."""

import argparse
import os
import shutil
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / "skills"
SHARED = ["prs", "adversarial-review"]
SKILLS = {"claude": [*SHARED, "deploy-prod"], "codex": [*SHARED, "claude-handoff"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", choices=["claude", "codex", "both"])
    parser.add_argument("skills", nargs="*", help="optional subset of skill names")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    home = Path.home()
    roots = {
        "claude": Path(os.getenv("CLAUDE_CONFIG_DIR") or home / ".claude") / "skills",
        "codex": home / ".agents" / "skills",
    }
    hosts = SKILLS if args.host == "both" else [args.host]
    unknown = set(args.skills) - {s for h in hosts for s in SKILLS[h]}
    if unknown:
        parser.error("Unavailable for this host: " + ", ".join(sorted(unknown)))
    operations = []
    for host in hosts:
        for name in SKILLS[host]:
            if args.skills and name not in args.skills:
                continue
            operations.append((SOURCE / name, roots[host] / name))
            if name == "deploy-prod":
                operations.append(
                    (
                        SOURCE / name / "scripts/prod-deploy-approve",
                        home / ".local/bin/prod-deploy-approve",
                    )
                )
    conflicts = []
    for source, dest in operations:
        print(source.relative_to(SOURCE), "->", dest)
        if os.path.lexists(dest):
            conflicts.append(dest)
        if dest.parent == roots["codex"]:
            legacy = (
                Path(os.getenv("CODEX_HOME") or home / ".codex") / "skills" / dest.name
            )
            if os.path.lexists(legacy) and legacy != dest:
                conflicts.append(legacy)
    if conflicts:
        sys.exit(
            "Existing installation detected. No changes made.\n"
            + "\n".join(map(str, conflicts))
        )
    if args.dry_run:
        return
    for source, dest in operations:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(
                source,
                dest,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
            )
        else:
            with source.open("rb") as src, dest.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            dest.chmod(0o755)
            print(
                "Hook still inactive. See examples/claude-settings.json and the README."
            )


if __name__ == "__main__":
    main()
