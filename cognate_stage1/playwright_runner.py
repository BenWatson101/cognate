"""Bounded Playwright CLI execution without inheriting agent terminal pipes."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

IS_WINDOWS = os.name == "nt"
DEFAULT_TIMEOUT = 20


def cli_command() -> list[str]:
    executable = shutil.which("playwright-cli")
    if not executable:
        raise OSError("playwright-cli not on PATH; run Cognate init first")
    shim = Path(executable)
    if IS_WINDOWS and shim.suffix.lower() in (".cmd", ".bat", ".ps1"):
        # npm's Windows global shim lives beside node_modules. Invoke the
        # actual JS entry point to avoid cmd.exe interpretation of arguments.
        entry = shim.parent / "node_modules/@playwright/cli/playwright-cli.js"
        adjacent_node = shim.parent / "node.exe"
        node = str(adjacent_node) if adjacent_node.is_file() else shutil.which("node")
        if not node or not entry.is_file():
            raise OSError("Cannot resolve the npm Playwright CLI entry point; "
                          "reinstall @playwright/cli globally with npm")
        return [node, str(entry)]
    return [executable]


def browser_args(args: list[str]) -> list[str]:
    """Default open to managed Chromium; respect explicit browser/config."""
    if any(a in ("--browser", "--config") or
           a.startswith(("--browser=", "--config=")) for a in args):
        return list(args)
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in ("-s", "--session"):
            index += 2
        elif arg.startswith(("-s=", "--session=")):
            index += 1
        else:
            break
    if index < len(args) and args[index] == "open":
        return [*args, "--browser=chromium"]
    return list(args)


def _output(stream) -> str:
    # Regular files do not wait for pipe EOF when a daemon stays alive.
    size = os.fstat(stream.fileno()).st_size
    stream.seek(0)
    return stream.read(size).decode("utf-8", errors="replace")


def run_isolated(command: list[str], *, cwd: Path, timeout: int) -> subprocess.CompletedProcess:
    """Wait for the CLI process, not for EOF or its persistent descendants."""
    if timeout <= 0:
        raise ValueError("Playwright timeout must be positive")
    options = ({"creationflags": subprocess.DETACHED_PROCESS |
                subprocess.CREATE_NEW_PROCESS_GROUP} if IS_WINDOWS
               else {"start_new_session": True})
    with tempfile.TemporaryFile(mode="w+b") as stdout, tempfile.TemporaryFile(mode="w+b") as stderr:
        process = subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL,
                                   stdout=stdout, stderr=stderr, close_fds=True,
                                   shell=False, **options)
        try:
            code = process.wait(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
            # Only terminate this invocation, never other browser sessions.
            process.kill()
            process.wait(timeout=5)
            if isinstance(exc, KeyboardInterrupt):
                raise
            raise subprocess.TimeoutExpired(command, timeout, output=_output(stdout),
                                            stderr=_output(stderr)) from exc
        return subprocess.CompletedProcess(command, code, _output(stdout), _output(stderr))


def invoke(args: list[str], *, cwd: Path, timeout: int = DEFAULT_TIMEOUT) -> int:
    """Pass through CLI output and exit status; never automatically retry."""
    if not args:
        raise ValueError("Supply Playwright CLI arguments after --")
    try:
        result = run_isolated([*cli_command(), *browser_args(args)], cwd=cwd, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        if exc.output:
            print(exc.output, end="", flush=True)
        if exc.stderr:
            print(exc.stderr, end="", file=sys.stderr, flush=True)
        print(f"Playwright command timed out after {timeout}s. The named session may still "
              "exist; inspect it before retrying.", file=sys.stderr, flush=True)
        return 124
    if result.stdout:
        print(result.stdout, end="", flush=True)
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr, flush=True)
    return result.returncode
