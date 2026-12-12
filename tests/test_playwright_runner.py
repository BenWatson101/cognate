from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from cognate_stage1 import playwright_runner as runner


class PlaywrightRunnerTest(unittest.TestCase):
    def test_default_browser_and_explicit_overrides(self):
        for args in (["open"], ["-s=demo", "open"], ["-s", "demo", "open"],
                     ["--session", "demo", "open"], ["--session=demo", "open"]):
            self.assertEqual(runner.browser_args(args), [*args, "--browser=chromium"])
        for args in (["open", "--browser=firefox"], ["open", "--browser", "webkit"],
                     ["--config", "custom.json", "open"], ["-s=demo", "snapshot"],
                     ["type", "open"]):
            self.assertEqual(runner.browser_args(args), args)

    def test_windows_npm_shim_resolves_direct_node_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shim = root / "playwright-cli.cmd"
            shim.touch()
            entry = root / "node_modules/@playwright/cli/playwright-cli.js"
            entry.parent.mkdir(parents=True)
            entry.touch()
            node = root / "node.exe"
            node.touch()
            with patch.object(runner, "IS_WINDOWS", True), patch.object(runner.shutil, "which", return_value=str(shim)):
                self.assertEqual(runner.cli_command(), [str(node), str(entry)])

    def test_exit_status_output_and_literal_arguments(self):
        arg = 'hello "world" & | $ % !'
        result = runner.run_isolated(
            [sys.executable, "-c", "import sys; print(sys.argv[1]); print('error', file=sys.stderr); sys.exit(7)", arg],
            cwd=Path.cwd(), timeout=10)
        self.assertEqual(result.returncode, 7)
        self.assertEqual(result.stdout.strip(), arg)
        self.assertEqual(result.stderr.strip(), "error")

    def test_persistent_descendant_does_not_block_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stop = root / "stop"
            child = ("import pathlib,time; p=pathlib.Path('stop'); "
                     "end=time.monotonic()+15; "
                     "exec('while not p.exists() and time.monotonic()<end:\\n time.sleep(0.05)')")
            parent = "import subprocess,sys; subprocess.Popen([sys.executable,'-c',sys.argv[1]]); print('ready', flush=True)"
            start = time.monotonic()
            try:
                result = runner.run_isolated([sys.executable, "-c", parent, child], cwd=root, timeout=5)
                self.assertEqual(result.stdout.strip(), "ready")
                self.assertEqual(result.returncode, 0)
                self.assertLess(time.monotonic() - start, 10)
            finally:
                stop.touch()
                time.sleep(0.2)

    def test_timeout_returns_partial_output_without_replaying(self):
        with self.assertRaises(subprocess.TimeoutExpired) as caught:
            runner.run_isolated([sys.executable, "-c", "import time; print('started', flush=True); time.sleep(30)"],
                                cwd=Path.cwd(), timeout=2)
        self.assertIn("started", caught.exception.output)

    def test_invoke_preserves_exit_and_timeout_status(self):
        output, errors = StringIO(), StringIO()
        with patch.object(runner, "cli_command", return_value=["cli"]), redirect_stdout(output), redirect_stderr(errors):
            with patch.object(runner, "run_isolated", return_value=subprocess.CompletedProcess([], 7, "ok\n", "err\n")) as run:
                self.assertEqual(runner.invoke(["-s=demo", "open"], cwd=Path.cwd()), 7)
                self.assertEqual(run.call_args.args[0], ["cli", "-s=demo", "open", "--browser=chromium"])
                self.assertEqual(run.call_args.kwargs["timeout"], 20)
            with patch.object(runner, "run_isolated", side_effect=subprocess.TimeoutExpired([], 2, output="partial\n")):
                self.assertEqual(runner.invoke(["snapshot"], cwd=Path.cwd(), timeout=2), 124)
        self.assertIn("ok", output.getvalue())
        self.assertIn("partial", output.getvalue())
        self.assertIn("err", errors.getvalue())
        self.assertIn("timed out", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
