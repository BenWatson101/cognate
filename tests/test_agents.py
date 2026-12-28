"""Upgrade old local and global snapshots without loading retired prompts."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from cognate_stage1 import cli


class AgentUpgradeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.gitdir = self.root / ".git"
        self.local = self.root / ".opencode/agents"
        self.local.mkdir(parents=True)
        self.pair = {"architect-partner", "implementer"}

    @staticmethod
    def previous(directory, name, opening, model):
        data = (f"---\r\nmodel: {model}\r\nmode: all\r\n---\r\n\r\n{opening}\r\n"
                "An older prompt with local edits.\r\n").encode()
        (directory / f"{name}.md").write_bytes(data)
        return data

    def test_runtime_only_bundles_two_primary_agents(self):
        with ZipFile(BytesIO(cli.runtime_archive())) as archive:
            roles = {Path(p).stem for p in archive.namelist() if "/opencode/" in p and p.endswith(".md")}
            self.assertEqual(roles, self.pair)

    def test_four_agent_install_migrates_once_including_colliding_implementer(self):
        old = {name: self.previous(self.local, name, f"You are the Cognate {title}.", f"vendor/{name}")
               for name, title in (("architecture-partner", "Architecture Partner"),
                                   ("vibe-coder", "Vibe Coder"),
                                   ("implementer-worker", "Implementer Worker"),
                                   ("implementer", "Implementer"))}
        result = cli.install_agents(self.root, "local", self.gitdir)
        self.assertEqual({path.stem for path in self.local.glob("*.md")}, self.pair)
        self.assertEqual({Path(p).stem: Path(p).read_bytes() for p in result["archived"]}, old)
        for path in result["archived"]:
            self.assertTrue(Path(path).is_relative_to(self.gitdir / "cognate/retired-agents"))
        implementer = (self.local / "implementer.md").read_text()
        self.assertIn("model: vendor/implementer", implementer)
        self.assertIn("mode: primary", implementer)
        self.assertIn("cognate_attach: allow", implementer)
        self.assertNotIn("An older prompt", implementer)
        self.assertIn("model: vendor/architecture-partner", (self.local / "architect-partner.md").read_text())
        again = cli.install_agents(self.root, "local", self.gitdir)
        self.assertEqual(again["archived"], [])
        self.assertEqual(len(again["preserved"]), 2)

    def test_preview_pair_migrates_with_model_preferences(self):
        self.previous(self.local, "builder",
                      "Continue the same conversation. Read the relevant code and use cognate_recall", "p/code")
        self.previous(self.local, "classmate",
                      "Act like a classmate at a whiteboard. Start with the user's model.", "p/think")
        result = cli.install_agents(self.root, "local", self.gitdir)
        self.assertEqual(len(result["archived"]), 2)
        self.assertEqual({path.stem for path in self.local.glob("*.md")}, self.pair)
        self.assertIn("model: p/code", (self.local / "implementer.md").read_text())
        self.assertIn("model: p/think", (self.local / "architect-partner.md").read_text())

    def test_unrelated_prompts_and_explicit_none_are_preserved(self):
        custom = {name: self.previous(self.local, name, "My independent agent.", "vendor/custom")
                  for name in ("builder", "implementer", "vibe-coder")}
        self.previous(self.local, "architecture-partner", "You are the Cognate Architecture Partner.", "p/old")
        cli.install_agents(self.root, "none", self.gitdir)
        self.assertTrue((self.local / "architecture-partner.md").exists())
        result = cli.install_agents(self.root, "local", self.gitdir)
        self.assertEqual(result["preserved"], [str(self.local / "implementer.md")])
        self.assertEqual(len(result["archived"]), 1)
        for name, data in custom.items():
            self.assertEqual((self.local / f"{name}.md").read_bytes(), data)

    def test_backup_conflict_keeps_original(self):
        old = self.previous(self.local, "implementer", "You are the Cognate Implementer.", "p/old")
        backup = self.gitdir / "cognate/retired-agents" / cli.digest(old) / "implementer.md"
        backup.parent.mkdir(parents=True)
        backup.write_bytes(b"changed")
        with self.assertRaisesRegex(cli.CognateError, "backup conflict"):
            cli.install_agents(self.root, "local", self.gitdir)
        self.assertEqual((self.local / "implementer.md").read_bytes(), old)
        self.assertEqual(backup.read_bytes(), b"changed")

    def test_global_and_local_migrate_independently(self):
        global_dir = self.root / "global"
        global_dir.mkdir()
        old = self.previous(global_dir, "implementer", "You are the Cognate Implementer.", "global/model")
        state = self.root / "state"
        with patch.object(cli, "opencode_agents", return_value=global_dir), \
                patch.object(cli, "state_home", return_value=state), \
                patch.object(cli.shutil, "which", return_value="opencode"):
            cli.install_agents(self.root, "local", self.gitdir)
            self.assertEqual((global_dir / "implementer.md").read_bytes(), old)
            result = cli.install_agents(self.root, "global", self.gitdir)
        self.assertEqual({p.stem for p in global_dir.glob("*.md")}, self.pair)
        self.assertTrue(Path(result["archived"][0]).is_relative_to(state))
        self.assertNotIn(b"global/model", (self.local / "implementer.md").read_bytes())
