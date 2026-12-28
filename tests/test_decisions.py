"""Exercise the installed zipapp, the hook in real repositories and the v1 adapter."""
from __future__ import annotations

from argparse import Namespace
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from cognate_stage1 import cli, decisions


class DecisionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="decision test ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.gitdir = self.root / ".git"
        self.launcher = self.root / ".cognate/cognate.py"
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "core.autocrlf", "false")
        self.turn = 0
        self.init()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, text=True).strip()

    def init(self):
        args = Namespace(repo=str(self.root), decisions=True, non_interactive=True, interviews=False)
        with patch.object(cli, "provision_playwright", side_effect=AssertionError), \
                patch.object(cli, "discover_profiles", return_value=[]):
            return cli.init_repo(args)

    def run_cli(self, *args, data=None):
        return subprocess.check_output([sys.executable, str(self.launcher), *args],
                                       cwd=self.root, text=True, encoding="utf-8",
                                       input=json.dumps(data) if data else None)

    def note(self, kind, summary="", sentence="", topic="shape", **extra):
        self.turn += 1
        data = dict(session="ses_A", message=f"msg_{self.turn}", agent="implementer",
                    topic=topic, kind=kind, summary=summary, sentence=sentence)
        return decisions.record(self.root, self.gitdir, {**data, **extra})

    def commit(self, *paths):
        self.git("add", "--", *paths)
        self.git("commit", "-qm", "test")
        return self.git("rev-parse", "HEAD")

    def test_retired_names_cannot_create_decisions(self):
        for agent in ("builder", "classmate", "architecture-partner", "vibe-coder", "implementer-worker"):
            with self.subTest(agent=agent), self.assertRaisesRegex(ValueError, "invalid agent"):
                self.note("select", "Ignore stale plugin call", agent=agent)

    def test_proposals_are_not_choices(self):
        self.note("explore", "L-shaped room support", "What if we supported L-shaped rooms?")
        self.note("propose", "Two overlapping rectangles", agent="architect-partner")
        state = self.note("constraint", "Preserve area locking", "That complicates area locking.")
        self.assertEqual(state["status"], "proposed")
        with self.assertRaises(ValueError):
            self.note("attach", files=["a"])
        self.assertEqual(self.note("understand", "Understands the model",
                                   "Yeah, that makes sense.")["status"], "proposed")
        for text in ("Yeah, that makes sense", "Looks good, commit and push", "Let's do that?",
                     "Let's do that if it works", "Let's not do that", "I approve nothing"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.note("approve", "Agrees", text)
        state = self.note("approve", "Adopt overlap model", "Yeah, let's do that")
        self.assertEqual(state["current"], 2)
        self.assertEqual(state["history"][1]["actor"], "ai")
        self.assertEqual(state["approved_by"], 5)
        self.assertEqual(state["understanding"], "acknowledged")
        self.note("propose", "Try polygons instead")
        self.assertEqual(self.note("reject", "Drop polygons", "No, drop polygons")["current"], 2)
        with self.assertRaises(ValueError):
            self.note("select", "Silently replace approved choice")
        state = self.note("choose", "Rectangle with a cutout", "Let’s represent them as rectangles with a cutout")
        self.assertEqual(state["status"], "human-choice")
        self.assertEqual(state["understanding"], "unknown")
        self.assertEqual(state["history"][-1]["supersedes"], 2)
        self.assertNotIn("approved_by", state)

    def test_ambiguous_approval_and_alternative_after_human_choice(self):
        self.note("choose", "Snap to axes", "Use axis alignment.")
        self.note("propose", "Use angle increments")
        self.note("propose", "Use length increments")
        with self.assertRaisesRegex(ValueError, "multiple alternatives"):
            self.note("approve", "Approve the last suggestion", "Let's do that.")
        item = decisions.read(self.gitdir)[0]
        self.assertEqual(item["status"], "human-choice")
        self.assertEqual(item["current"], 1)
        self.assertEqual(item["proposals"], [2, 3])

    def test_delegation_is_one_choice_in_one_topic_in_one_session(self):
        self.note("delegate", "Choose snapping math", "Figure out the snapping mathematics yourself")
        for params in ({"session": "ses_B"}, {"topic": "delete-category"}):
            self.assertEqual(self.note("select", "Use a default", **params)["status"], "assumed")
        selected = self.note("select", "Closed-form inverse")
        self.assertEqual(selected["status"], "delegated")
        self.assertEqual(selected["history"][-1]["delegated_by"], 1)
        self.assertEqual(self.note("select", "Another method")["status"], "assumed")
        self.assertEqual(len(decisions.read(self.gitdir, "ses_A")), 2)
        self.note("delegate", "Placement", "Use your best judgement")
        self.note("reject", "Withdraw permission", "No, leave that to me")
        self.assertEqual(self.note("select", "Status bar")["status"], "assumed")

    def test_one_signal_cannot_delegate_multiple_topics(self):
        for _ in range(2):
            self.note("delegate", "Grid placement", "Use your best judgement.", message="msg_one")
        with self.assertRaisesRegex(ValueError, "another decision"):
            self.note("delegate", "Math", "Use your best judgement.", message="msg_one", topic="math")
        self.assertEqual(self.note("select", "Inverse", topic="math")["status"], "assumed")
        self.note("delegate", "Math", "You choose the math.", message="msg_one", topic="math", position=2)
        self.assertEqual(self.note("select", "Inverse", topic="math")["status"], "delegated")

    def test_retries_and_unsafe_notes(self):
        for _ in range(2):
            result = self.note("propose", "Snap by length", message="msg_first")
        self.assertEqual(len(result["history"]), 1)
        with self.assertRaises(ValueError):
            self.note("approve", "OK", "Let's do that", message="msg_first")
        for param in ({"session": "../oops"}, {"topic": "../oops"}, {"agent": "other"},
                      {"summary": "password=secret"}, {"summary": "line\nbreak"}):
            with self.assertRaises(ValueError):
                self.note("select", **{"summary": "Use a default", **param})
        self.assertEqual(len(decisions.read(self.gitdir)[0]["history"]), 1)

    def test_commit_freezes_claims_without_granting_authority(self):
        self.note("select", "Fall back to uncategorized", reason="Keep items visible")
        self.note("delegate", "Place grid interval", "You choose where it goes", topic="grid")
        self.note("select", "Use status bar", topic="grid")
        paths = ["-canvas-é.txt", "grid.txt"]
        for path in paths:
            (self.root / path).write_text("demo")
        self.note("attach", files=paths[:1])
        self.note("attach", topic="grid", files=paths[1:])
        sha = self.commit(*paths)
        items = decisions.read(self.gitdir, sha=sha)
        self.assertEqual([item["status"] for item in items], ["delegated", "assumed"])
        self.assertEqual(items[1]["understanding"], "unknown")
        self.assertFalse((self.gitdir / "cognate/queue").exists())
        self.assertFalse((self.root / ".cognate/provenance").exists())
        self.assertEqual(decisions.reconcile(self.root, self.gitdir, sha)["matched"], [])
        self.note("approve", "Adopt fallback", "Let's do that")
        self.assertEqual(decisions.read(self.gitdir, sha=sha), items)
        doc = self.run_cli("decisions", "list", "--commit", "HEAD", "--markdown")
        for value in (sha, "assumed", "Keep items visible", paths[0], "delegated by #1"):
            self.assertIn(value, doc)
        self.assertNotIn("Adopt fallback", doc)

    def test_partial_different_and_stale_claims(self):
        self.note("select", "Use an inverse")
        a, b = self.root / "a", self.root / "b"
        a.write_text("v1")
        b.write_text("v1")
        self.note("attach", files=["a", "b"])
        self.assertEqual(decisions.read(self.gitdir, sha=self.commit("a")), [])
        a.write_text("v2")
        self.assertEqual(decisions.read(self.gitdir, sha=self.commit("a", "b")), [])
        a.write_text("v3")
        self.note("attach", files=["a"])
        a.write_text("changed after snapshot")
        self.assertEqual(decisions.read(self.gitdir, sha=self.commit("a")), [])
        self.assertIn("snapshot", decisions.read(self.gitdir)[0])
        a.unlink()
        self.note("attach", files=["a"])
        self.assertEqual(len(decisions.read(self.gitdir, sha=self.commit("a"))), 1)

    def test_supersession_and_paths(self):
        self.note("select", "Snap lengths by increment")
        (self.root / "canvas").write_text("new")
        for bad in ("../escape", str(self.root / "canvas"), ".git/config", "missing", "."):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.note("attach", files=[bad])
        with self.assertRaises(ValueError):
            self.note("attach", agent="architect-partner", files=["canvas"])
        self.note("attach", files=["canvas"])
        self.note("choose", "Align to axes", "I want alignment to horizontal and vertical references")
        self.assertEqual(decisions.read(self.gitdir, sha=self.commit("canvas")), [])

    def test_setup_pause_doctor_and_uninstall(self):
        agents = self.root / ".opencode/agents"
        plugin = self.root / ".opencode/plugins/cognate.js"
        self.assertEqual(sorted(p.stem for p in agents.glob("*.md")), ["architect-partner", "implementer"])
        self.assertTrue(plugin.exists())
        self.assertFalse((self.root / ".agents").exists())
        (agents / "architect-partner.md").write_text("My custom version")
        self.run_cli("decisions", "pause")
        self.init()
        self.assertTrue(json.loads(self.run_cli("decisions", "record", data={"kind": "noop"}))["paused"])
        self.assertFalse((self.gitdir / "cognate/decisions.db").exists())
        self.assertEqual((agents / "architect-partner.md").read_text(), "My custom version")
        with patch.object(cli.shutil, "which", return_value="/test/bin"):
            self.assertTrue(cli.doctor(Namespace(repo=str(self.root)))["ok"])
        self.run_cli("decisions", "resume")
        self.note("select", "Choice")
        self.run_cli("uninstall")
        self.assertFalse(plugin.exists())
        self.assertFalse((self.gitdir / "hooks/post-commit").exists())
        self.assertTrue((self.gitdir / "cognate/decisions.db").exists())

    def test_existing_hook_and_conflicts(self):
        self.run_cli("uninstall")
        hook = self.gitdir / "hooks/post-commit"
        original = b"#!/bin/sh\necho previous >> ran\n"
        hook.write_bytes(original)
        hook.chmod(0o755)
        self.init()
        self.init()
        (self.root / "a").write_text("a")
        self.commit("a")
        self.assertEqual((self.root / "ran").read_text(), "previous\n")
        self.run_cli("uninstall")
        self.assertEqual(hook.read_bytes(), original)
        plugin = self.root / ".opencode/plugins/cognate.js"
        plugin.write_text("user plugin")
        with self.assertRaisesRegex(cli.CognateError, "conflict"):
            self.init()
        self.assertEqual(plugin.read_text(), "user plugin")
        self.assertEqual(hook.read_bytes(), original)

    def test_interview_sees_count_only_and_survives_database_failure(self):
        settings = self.gitdir / "cognate/settings.json"
        cli.atomic_json(settings, {**cli.read_json(settings), "interviews": True})
        self.note("select", "Local only")
        (self.root / "a").write_text("a")
        self.note("attach", files=["a"])
        sha = self.commit("a")
        event = cli.read_json(self.gitdir / f"cognate/queue/{sha}.json")
        self.assertEqual(event["decision_matches"], 1)
        self.assertNotIn("Local only", json.dumps(event))
        with patch.object(decisions, "reconcile", side_effect=sqlite3.OperationalError("busy")):
            result = cli.review_trigger(Namespace(repo=str(self.root), ref="HEAD"))
        self.assertTrue(result["queued"])
        self.assertEqual(result["decisions"]["error"], "busy")

    @unittest.skipUnless(shutil.which("node"), "Node required to exercise plugin")
    def test_opencode_v1_adapter(self):
        # Stand in for the host's schema builder. Exercise the actual JS hooks,
        # subprocess protocol, local launcher, zipapp and Git hook.
        modules = self.root / ".opencode/node_modules/@opencode-ai/plugin"
        modules.mkdir(parents=True)
        (self.root / ".opencode/package.json").write_text('{"type":"module"}')
        (modules / "package.json").write_text('{"type":"module","main":"index.js"}')
        (modules / "index.js").write_text("""
export const tool = definition => definition
tool.schema = new Proxy({}, {get: () => () => tool.schema})
""")
        subprocess.run(["node", "--input-type=module"], cwd=self.root, text=True, check=True,
                       input=Path(__file__).with_name("decision_adapter.mjs").read_text(encoding="utf-8"))
        sha = self.commit("canvas.txt")
        record = decisions.read(self.gitdir, sha=sha)[0]
        self.assertEqual(record["status"], "approved")
        self.assertEqual([item["recorded_by"] for item in record["history"]],
                         ["architect-partner", "architect-partner", "implementer"])
        db = self.gitdir / "cognate/decisions.db"
        self.assertNotIn(b"PRIVATE-MARKER", db.read_bytes())
