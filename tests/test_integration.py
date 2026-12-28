from __future__ import annotations

from argparse import Namespace
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from cognate_stage1 import cli


class Receiver(BaseHTTPRequestHandler):
    events: list[dict] = []
    secret = ""

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        expected = hmac.new(self.secret.encode(), body, hashlib.sha256).hexdigest()
        assert self.headers["X-Hub-Signature-256"] == f"sha256={expected}"
        event = json.loads(body)
        assert self.headers["X-GitHub-Delivery"] == event["commit"]
        self.events.append(event)
        self.send_response(202)
        self.end_headers()

    def log_message(self, *_args: object) -> None:
        pass


def command(*args: str, cwd: Path | None = None, input: str | None = None) -> str:
    proc = subprocess.run(args, cwd=cwd, input=input, text=True, capture_output=True)
    if proc.returncode:
        raise AssertionError(f"{args}: {proc.stdout} {proc.stderr}")
    return proc.stdout.strip()


class IntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        environment = patch.dict(os.environ, {
            "COGNATE_HOME": str(self.base / "cognate-home"),
            "COGNATE_OPENCODE_AGENT_DIR": str(self.base / "global-agents"),
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.real_provision_playwright = cli.provision_playwright
        browser = patch.object(cli, "provision_playwright", return_value={
            "version": "test", "skill": {
                "SKILL.md": b"---\nname: playwright-cli\ndescription: Browser automation\n---\n",
                "references/example.md": b"supporting reference\n",
            }, "config": b'{"browser":{"browserName":"chromium"}}\n',
        })
        browser.start()
        self.addCleanup(browser.stop)
        profiles = patch.object(cli, "discover_profiles", return_value=[])
        profiles.start()
        self.addCleanup(profiles.stop)

    def repo(self, name: str, hook: bool = False) -> Path:
        root = self.base / name
        root.mkdir()
        command("git", "init", "-q", str(root))
        command("git", "config", "user.name", "Cognate Test", cwd=root)
        command("git", "config", "user.email", "test@example.invalid", cwd=root)
        if hook:
            path = root / ".git/hooks/post-commit"
            path.write_text("#!/bin/sh\necho original >> hook-ran.txt\n", encoding="utf-8")
            path.chmod(0o755)
        (root / "app.txt").write_text("first\n", encoding="utf-8")
        command("git", "add", "app.txt", cwd=root)
        command("git", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "initial", cwd=root)
        return root

    def init(self, root: Path, profile: str | None = None, agents: str = "local") -> dict:
        args = Namespace(repo=str(root), agents=agents, hermes_profile=profile,
                         interviews=bool(profile), provenance=True, non_interactive=True)
        if profile:
            with patch.object(cli, "discover_profiles", return_value=["default", "executor"]), \
                 patch.object(cli, "install_profile", return_value={"profile": profile}):
                return cli.init_repo(args)
        return cli.init_repo(args)

    def commit(self, root: Path, message: str) -> str:
        command("git", "add", "app.txt", cwd=root)
        command("git", "commit", "-qm", message, cwd=root)
        return command("git", "rev-parse", "HEAD", cwd=root)

    def test_snapshots_two_repos_hook_queue_and_uninstall(self) -> None:
        first, second = self.repo("first", hook=True), self.repo("second")
        cli.install_global(Namespace())
        self.init(first, "executor")
        self.init(second, "executor")
        skills = first / ".agents/skills"
        self.assertEqual(len(list(skills.glob("*/SKILL.md"))), 13)
        self.assertTrue((skills / "delegation-recovery/SKILL.md").is_file())
        for name in ("ui-workflow", "web-design-guidelines", "emil-design-eng"):
            self.assertEqual((skills / name / "SKILL.md").read_bytes(), cli.bundled_skills()[name]["SKILL.md"])
        for relative in ("web-design-guidelines/references/command.md",
                         "web-design-guidelines/LICENSE.txt", "emil-design-eng/LICENSE.txt"):
            self.assertTrue((skills / relative).is_file())
        for file in (skills / "uiux").rglob("*.md"):
            self.assertNotIn("ux-store", file.read_text(encoding="utf-8"))
        verification = (skills / "ui-verification/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("visual critique unverified", " ".join(verification.split()))
        architecture_skill = skills / "collaborative-architecture-reasoning/SKILL.md"
        self.assertIn("name: collaborative-architecture-reasoning", architecture_skill.read_text(encoding="utf-8"))
        self.assertEqual(architecture_skill.read_bytes(), cli.bundled_skills()["collaborative-architecture-reasoning"]["SKILL.md"])
        self.assertEqual(architecture_skill.read_bytes(), (second / ".agents/skills/collaborative-architecture-reasoning/SKILL.md").read_bytes())
        self.assertFalse((skills / "contract-author").exists())
        research = (skills / "research/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("name: research", research)
        self.assertIn('opencode/slash: "true"', research)
        self.assertTrue((skills / "playwright-cli/references/example.md").is_file())
        self.assertTrue((skills / "ui-verification/SKILL.md").is_file())
        self.assertTrue((skills / "uiux/references/design-workflow.md").is_file())
        (skills / "ui-verification/SKILL.md").write_text("user version\n", encoding="utf-8")
        role = first / ".opencode/agents/implementer.md"
        role.write_text(role.read_text(encoding="utf-8") + "\nmodel: user-choice\n", encoding="utf-8")
        self.init(first, "executor")
        self.assertIn("model: user-choice", role.read_text(encoding="utf-8"))
        self.assertIn("collaborative-architecture-reasoning", (second / ".opencode/agents/architect-partner.md").read_text(encoding="utf-8"))
        self.assertEqual((skills / "ui-verification/SKILL.md").read_text(encoding="utf-8"), "user version\n")
        for name in cli.ROLE_NAMES:
            installed_role = (second / ".opencode/agents" / f"{name}.md").read_text(encoding="utf-8")
            self.assertIn("ui-workflow", installed_role)
            self.assertIn("mode: primary", installed_role)
            self.assertNotIn("implementer-worker", installed_role)
            if name == "architect-partner":
                self.assertIn('"*": deny', installed_role)
                self.assertIn("read: allow", installed_role)
                self.assertNotIn("cognate_attach: allow", installed_role)
            else:
                self.assertIn("task: deny", installed_role)
                self.assertIn("cognate_attach: allow", installed_role)
        self.assertEqual({p.stem for p in (first / ".opencode/agents").glob("*.md")},
                         {"architect-partner", "implementer"})
        self.assertFalse((first / ".opencode/plugins/cognate.js").exists())
        for root in (first, second):
            (root / "app.txt").write_text("second\n", encoding="utf-8")
            sha = self.commit(root, "feature")
            queued = root / f".git/cognate/queue/{sha}.json"
            self.assertTrue(queued.exists())
            self.assertEqual(cli.read_json(queued)["repo"], str(root))
        Receiver.events = []
        Receiver.secret = "test-secret"
        server = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            cli.atomic_json(cli.state_home() / "profiles/executor.json", {
                "secret": Receiver.secret,
                "url": f"http://127.0.0.1:{server.server_port}/webhooks/cognate-commit-review"})
            self.assertEqual(cli.retry_repo(Namespace(repo=str(first)))["delivered"], 1)
            self.assertEqual(cli.retry_repo(Namespace(repo=str(second)))["delivered"], 1)
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual({event["repo"] for event in Receiver.events}, {str(first), str(second)})
        self.assertEqual({event["commit"] for event in Receiver.events},
                         {command("git", "rev-parse", "HEAD", cwd=first),
                          command("git", "rev-parse", "HEAD", cwd=second)})
        self.assertTrue((first / "hook-ran.txt").exists())
        cli.uninstall_repo(Namespace(repo=str(first)))
        self.assertIn("echo original", (first / ".git/hooks/post-commit").read_text())
        self.assertTrue(role.exists())
        cli.uninstall_repo(Namespace(repo=str(second)))
        self.assertFalse((second / ".git/hooks/post-commit").exists())

    @patch.object(cli.shutil, "which", return_value="opencode")
    def test_global_agents_optional(self, _which) -> None:
        root = self.repo("global")
        self.init(root, agents="global")
        self.assertFalse((root / ".opencode/agents").exists())
        self.assertEqual({p.stem for p in (self.base / "global-agents").glob("*.md")},
                         {"architect-partner", "implementer"})
        self.init(root, agents="global")

    @patch.object(cli.shutil, "which", return_value="opencode")
    def test_enable_capture_preserves_global_role_placement(self, _which):
        root = self.repo("global-capture")
        self.init(root, agents="global")
        result = cli.init_repo(Namespace(repo=str(root), decisions=True, non_interactive=True))
        self.assertEqual(result["agents"]["mode"], "global")
        self.assertEqual(len(result["agents"]["preserved"]), 2)
        self.assertFalse((root / ".opencode/agents").exists())
        self.assertTrue((root / ".opencode/plugins/cognate.js").is_file())
        self.assertTrue(cli.doctor(Namespace(repo=str(root)))["ok"])

    def test_skill_conflict_and_missing_node_are_clear(self) -> None:
        root = self.repo("skill-conflict")
        conflict = root / ".agents/skills/uiux"
        conflict.parent.mkdir(parents=True)
        conflict.write_text("user file\n", encoding="utf-8")
        with self.assertRaisesRegex(cli.CognateError, "project skill conflict"):
            self.init(root)
        self.assertEqual(conflict.read_text(encoding="utf-8"), "user file\n")
        with patch.object(cli.shutil, "which", return_value=None):
            with self.assertRaisesRegex(cli.CognateError, r"Node.js 20\+"):
                self.real_provision_playwright(self.base)

    def test_desktop_session_lookup_requires_exact_finished_delivery(self) -> None:
        database = self.base / "state.db"
        with sqlite3.connect(database) as connection:
            connection.execute("CREATE TABLE sessions (id TEXT, chat_id TEXT, started_at REAL)")
            connection.execute("CREATE TABLE messages (session_id TEXT, role TEXT, content TEXT, finish_reason TEXT)")
            connection.execute("INSERT INTO sessions VALUES ('wrong', ?, 1)",
                               ("webhook:cognate-commit-review:other",))
            connection.execute("INSERT INTO sessions VALUES ('wanted', ?, 2)",
                               ("webhook:cognate-commit-review:" + "a" * 40,))
            connection.execute("INSERT INTO messages VALUES ('wanted', 'assistant', '', 'tool_calls')")
        self.assertIsNone(cli.completed_interview_session(database, "a" * 40))
        with sqlite3.connect(database) as connection:
            connection.execute("INSERT INTO messages VALUES ('wanted', 'assistant', 'Interview question', 'stop')")
        self.assertEqual(cli.completed_interview_session(database, "a" * 40), "wanted")
        self.assertIsNone(cli.completed_interview_session(database, "b" * 40))

    def test_legacy_repo_requires_explicit_interview_choice(self) -> None:
        root = self.repo("legacy")
        cli.atomic_json(root / ".git/cognate/install.json", {"hook_hash": "old-hook"})
        with self.assertRaisesRegex(cli.CognateError, "legacy repository needs a Hermes choice"):
            cli.init_repo(Namespace(repo=str(root), agents="local", hermes_profile=None,
                                    interviews=None, provenance=None, non_interactive=True))

    def test_ai_architecture_and_exact_provenance(self) -> None:
        root = self.repo("provenance")
        self.init(root, "executor")
        design = root / "design.md"
        design.write_text("OUTCOME: task list\nBOUNDARY: app.txt\nMODEL: one file\n"
                          "OWNERSHIP / LIFECYCLE: repository\nINVARIANTS: readable\n"
                          "ASSUMPTIONS: local\nTRADEOFFS: simple\nDEFERRED: sync\n"
                          "VERIFICATION: inspect\n", encoding="utf-8")
        cli.architecture_put(Namespace(repo=str(root), id="task-list", file=str(design)))
        (root / "app.txt").write_text("AI change\n", encoding="utf-8")
        pending = cli.contribution_add(Namespace(repo=str(root), architecture_owner="ai",
            role="implementer", decision="task-list",
            intent="create task list", files="app.txt"))
        command("git", "add", ".cognate/architecture/records/task-list.md", cwd=root)
        sha = self.commit(root, "AI task list")
        consumed = cli.read_json(root / ".cognate/provenance/commits" / f"{sha}.json")
        self.assertEqual(consumed["contributions"][0]["architecture_owner"], "ai")
        self.assertFalse(Path(pending["path"]).exists())

        (root / "app.txt").write_text("recorded version\n", encoding="utf-8")
        unmatched = cli.contribution_add(Namespace(repo=str(root), architecture_owner="human",
            role="implementer", decision=None,
            intent="user design", files="app.txt"))
        (root / "app.txt").write_text("different committed version\n", encoding="utf-8")
        sha2 = self.commit(root, "changed after recording")
        self.assertFalse((root / ".cognate/provenance/commits" / f"{sha2}.json").exists())
        self.assertTrue(Path(unmatched["path"]).exists())

    def test_named_hermes_profile_is_explicit(self) -> None:
        calls = []
        values = {"platforms.webhook.extra.port": "8765",
                  "platforms.webhook.enabled": "true"}
        route = {"value": None}

        def config(key: str, profile: str = "default") -> str:
            if profile == "default":
                return "9001" if key == "platforms.webhook.extra.port" else "true"
            self.assertEqual(profile, "executor")
            return values[key]

        def fake_run(*args: str, **_kwargs: object) -> str:
            calls.append(args)
            if "set" in args and cli.ROUTE in args:
                route["value"] = json.loads(args[-1])
            return ""

        with patch.object(cli, "profile_home", return_value=self.base / "profile"), \
             patch.object(cli, "config_text", side_effect=config), \
             patch.object(cli, "route_config", side_effect=lambda _profile, key=cli.ROUTE: route["value"] if key == cli.ROUTE else None), \
             patch.object(cli, "run", side_effect=fake_run):
            self.assertEqual(cli.install_profile("executor")["profile"], "executor")
            self.assertEqual(cli.read_json(cli.state_home() / "profiles/executor.json")["url"],
                             "http://127.0.0.1:9001/p/executor/webhooks/cognate-commit-review-executor")
            self.assertEqual(cli.subscriptions(self.base / "profile/webhook_subscriptions.json")
                             ["cognate-commit-review-executor"]["toolsets"],
                             ["terminal", "file", "skills", "memory"])
            # A prior text hash may have come from Hermes' masked output.
            manifest = cli.state_home() / "profiles/executor.json"
            state = cli.read_json(manifest)
            state["route_hash"] = "old-masked-output-hash"
            cli.atomic_json(manifest, state)
            self.assertEqual(cli.install_profile("executor")["profile"], "executor")
            self.assertTrue((self.base / "profile/skills/workflow/cognate-stage1-interview/SKILL.md").exists())
            cli.uninstall_global(Namespace())
        self.assertTrue(calls)
        self.assertTrue(all(call[:3] == ("hermes", "-p", "executor") for call in calls))
        self.assertFalse((self.base / "profile/skills/workflow/cognate-stage1-interview/SKILL.md").exists())

    def test_named_profile_accepts_verified_legacy_skill_copy(self) -> None:
        default_home = self.base / "hermes-default"
        profile_home = self.base / "interviewer"
        legacy_files = {}
        for skill in ("cognate-stage1-interview", "cognate-stage1-review-state"):
            relative = Path("skills/workflow") / skill / "SKILL.md"
            old = default_home / relative
            cloned = profile_home / relative
            old.parent.mkdir(parents=True, exist_ok=True)
            cloned.parent.mkdir(parents=True, exist_ok=True)
            old.write_bytes(b"verified old Cognate skill\n")
            cloned.write_bytes(old.read_bytes())
            legacy_files[str(old)] = hashlib.sha256(old.read_bytes()).hexdigest()
        cli.atomic_json(cli.state_home() / "install.json", {"files": legacy_files})
        route = {"value": None}

        def config(key: str, _profile: str = "default") -> str:
            return "8644" if key.endswith("port") else "true"

        def fake_run(*args: str, **_kwargs: object) -> str:
            if "set" in args and cli.ROUTE in args:
                route["value"] = json.loads(args[-1])
            return ""

        with patch.object(cli, "profile_home", return_value=profile_home), \
             patch.object(cli, "hermes_home", return_value=default_home), \
             patch.object(cli, "config_text", side_effect=config), \
             patch.object(cli, "route_config", side_effect=lambda _profile, key=cli.ROUTE: route["value"] if key == cli.ROUTE else None), \
             patch.object(cli, "run", side_effect=fake_run):
            cli.install_profile("interviewer")
        self.assertIn(b"Cognate Commit Interview",
                      (profile_home / "skills/workflow/cognate-stage1-interview/SKILL.md").read_bytes())

    def test_hermes_route_lookup_requests_unmasked_json(self) -> None:
        route = cli.route_value("known-secret")
        response = subprocess.CompletedProcess([], 0, json.dumps(route), "")
        with patch.object(cli.subprocess, "run", return_value=response) as process:
            self.assertEqual(cli.route_config("interviewer"), route)
        args = process.call_args.args[0]
        self.assertEqual(args, cli.hermes_command("interviewer", "config", "get", "--raw", "--json", cli.ROUTE))
        missing = subprocess.CompletedProcess([], 1, "", "warning\nConfig key not set: route\n")
        with patch.object(cli.subprocess, "run", return_value=missing):
            self.assertIsNone(cli.route_config("interviewer"))
            self.assertEqual(cli.config_text(cli.ROUTE, "interviewer"), "Config key not set: route")

    def test_webhook_url_without_multiplexer_uses_profile_port(self) -> None:
        with patch.object(cli, "config_text", return_value="Config key not set: gateway.multiplex_profiles"):
            self.assertEqual(cli.webhook_url("interviewer", 8777),
                             "http://127.0.0.1:8777/webhooks/cognate-commit-review")

    def test_subscription_preserves_other_routes_and_detects_conflicts(self) -> None:
        path = self.base / "hermes/webhook_subscriptions.json"
        cli.atomic_json(path, {"existing": {"secret": "other"}})
        route = {**cli.route_value("ours"), "profile": "interviewer"}
        self.assertTrue(cli.install_subscription(path, "cognate-commit-review-interviewer", route, False))
        self.assertTrue(cli.install_subscription(path, "cognate-commit-review-interviewer", route, True))
        with self.assertRaisesRegex(cli.CognateError, "subscription conflict"):
            cli.install_subscription(path, "cognate-commit-review-interviewer",
                                     {**route, "prompt": "changed"}, True)
        cli.remove_subscription(path, "cognate-commit-review-interviewer", route)
        self.assertEqual(cli.subscriptions(path), {"existing": {"secret": "other"}})

    def test_rationale_is_queryable_and_portable(self) -> None:
        root = self.repo("rationale")
        self.init(root)
        store = root / ".cognate/intent-store/client.py"
        command(sys.executable, str(store), "put", "--sha", "abc1234", "--slug", "small-module",
                "--file", "-", cwd=root, input="User chose a small module for clarity.")
        found = json.loads(command(sys.executable, str(store), "find", "clarity", cwd=root))
        self.assertEqual(found["count"], 1)
        path = ".cognate/intent-store/records/abc1234-small-module.md"
        ignored = subprocess.run(["git", "check-ignore", "-q", path], cwd=root)
        self.assertNotEqual(ignored.returncode, 0)


if __name__ == "__main__":
    unittest.main()
