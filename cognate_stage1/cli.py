"""Install and run the small Cognate/OpenCode/Hermes integration.

The post-commit path reconciles exact file claims and optionally queues a
Hermes interview. It never generates rationale or changes a review bookmark.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from io import BytesIO
from importlib import resources
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import urlsplit, urlunsplit
from . import provenance as contribution_store
from . import decisions
from .agents import ROLE_NAMES, carry_model, previous_snapshots
from . import playwright_runner
from . import session_recovery


ROUTE = "platforms.webhook.extra.routes.cognate-commit-review"
MARK = "# cognate-stage1"
SKILL_NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class CognateError(Exception):
    pass


def run(*args: str, cwd: Path | None = None) -> str:
    try:
        proc = subprocess.run(args, cwd=cwd, text=True, capture_output=True,
                              encoding="utf-8", errors="replace",
                              timeout=45 if args and args[0] == "hermes" else None)
    except subprocess.TimeoutExpired as exc:
        raise CognateError(f"{' '.join(args[:2])} timed out") from exc
    if proc.returncode:
        raise CognateError(f"{' '.join(args[:2])} failed: {proc.stderr.strip() or proc.stdout.strip()}")
    return proc.stdout.strip()


def state_home() -> Path:
    override = os.environ.get("COGNATE_HOME")
    if override:
        return Path(override).resolve()
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "cognate"
    return Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "cognate"


def hermes_home() -> Path:
    override = os.environ.get("HERMES_HOME")
    if override:
        return Path(override).resolve()
    return Path.home() / ".hermes"


def opencode_agents() -> Path:
    override = os.environ.get("COGNATE_OPENCODE_AGENT_DIR")
    return Path(override).resolve() if override else Path.home() / ".config/opencode/agent"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".cognate-", delete=False) as tmp:
        tmp.write(data)
        temp = Path(tmp.name)
    os.replace(temp, path)


def atomic_json(path: Path, value: object) -> None:
    atomic_bytes(path, (json.dumps(value, indent=2, sort_keys=True) + "\n").encode())


def read_json(path: Path) -> dict:
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CognateError(f"cannot read {path}: {exc}") from exc
    if not isinstance(result, dict):
        raise CognateError(f"invalid manifest: {path}")
    return result


def asset(relative: str) -> bytes:
    return resources.files("cognate_stage1").joinpath("assets", *relative.split("/")).read_bytes()


def resource_tree(directory) -> dict[str, bytes]:
    """Read a complete packaged skill, including its supporting resources."""
    files = {}

    def walk(folder, prefix: str = "") -> None:
        for entry in folder.iterdir():
            relative = prefix + entry.name
            if entry.is_dir():
                walk(entry, relative + "/")
            elif entry.is_file():
                files[relative] = entry.read_bytes()

    walk(directory)
    return files


def bundled_skills() -> dict[str, dict[str, bytes]]:
    base = resources.files("cognate_stage1").joinpath("assets", "skills")
    result = {}
    for entry in base.iterdir():
        if not entry.is_dir():
            continue
        tree = resource_tree(entry)
        skill = tree.get("SKILL.md", b"").decode("utf-8")
        match = re.match(r"\A---\s*\n(.*?)\n---", skill, re.S)
        name = re.search(r"(?m)^name:\s*(\S+)\s*$", match.group(1)) if match else None
        description = re.search(r"(?m)^description:\s*(.+)$", match.group(1)) if match else None
        if (not name or name.group(1) != entry.name or not SKILL_NAME.fullmatch(entry.name)
                or not description or not 1 <= len(description.group(1)) <= 1024):
            raise CognateError(f"invalid bundled skill metadata: {entry.name}")
        result[entry.name] = tree
    return result


def playwright_command(*args: str, cwd: Path, timeout: int = 300) -> str:
    try:
        proc = playwright_runner.run_isolated(list(args), cwd=cwd, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise CognateError(f"Playwright setup timed out: {' '.join(args[:2])}") from exc
    if proc.returncode:
        details = (proc.stderr or proc.stdout).strip()
        raise CognateError(f"Playwright setup failed ({' '.join(args[:2])}): {details}")
    return proc.stdout.strip()


def provision_playwright(staging: Path) -> dict:
    """Use the official CLI in isolation; it provisions its browser and skill."""
    node = shutil.which("node")
    npm = shutil.which("npm")
    if not node or not npm:
        raise CognateError("Playwright needs Node.js 20+ and npm on PATH")
    version = playwright_command(node, "--version", cwd=staging, timeout=15)
    match = re.match(r"v?(\d+)", version)
    if not match or int(match.group(1)) < 20:
        raise CognateError(f"Playwright needs Node.js 20+; found {version}")
    try:
        package = subprocess.run((npm, "list", "-g", "@playwright/cli", "--depth=0", "--json"),
                                 text=True, capture_output=True, timeout=30)
    except subprocess.TimeoutExpired as exc:
        raise CognateError("npm package lookup timed out while checking @playwright/cli") from exc
    try:
        installed = "@playwright/cli" in json.loads(package.stdout).get("dependencies", {})
    except (ValueError, AttributeError):
        installed = False
    if not installed:
        playwright_command(npm, "install", "-g", "@playwright/cli@latest", cwd=staging)
    executable = playwright_runner.cli_command()
    cli_version = playwright_command(*executable, "--version", cwd=staging, timeout=15)
    playwright_command(*executable, "install", "--skills=agents", cwd=staging)
    playwright_command(*executable, "install-browser", "chromium", cwd=staging)
    skill_path = staging / ".agents/skills/playwright-cli"
    config_path = staging / ".playwright/cli.config.json"
    if not (skill_path / "SKILL.md").is_file() or not config_path.is_file():
        raise CognateError("Playwright CLI did not generate its skill and browser configuration")
    session = "cognate-init-" + secrets.token_hex(4)
    try:
        playwright_command(*executable, f"-s={session}", "open", "about:blank",
                           "--browser=chromium", cwd=staging, timeout=60)
        playwright_command(*executable, f"-s={session}", "snapshot", cwd=staging, timeout=30)
    except (CognateError, OSError):
        # Keep the original launch/snapshot failure even if cleanup also fails.
        try:
            playwright_command(*executable, f"-s={session}", "close", cwd=staging, timeout=30)
        except (CognateError, OSError) as cleanup:
            print(f"Playwright setup cleanup failed: {cleanup}", file=sys.stderr)
        raise
    else:
        playwright_command(*executable, f"-s={session}", "close", cwd=staging, timeout=30)
    return {"version": cli_version, "skill": resource_tree(skill_path),
            "config": config_path.read_bytes()}


def install_skill_snapshots(root: Path, official_playwright: dict) -> dict:
    skills = bundled_skills()
    if "playwright-cli" in skills:
        raise CognateError("bundled skill name conflicts with official playwright-cli")
    skills["playwright-cli"] = official_playwright["skill"]
    base = root / ".agents/skills"
    created, preserved = [], []
    for name, tree in sorted(skills.items()):
        target = base / name
        if target.exists():
            if not target.is_dir() or not (target / "SKILL.md").is_file():
                raise CognateError(f"project skill conflict: {target}")
            preserved.append(name)
            continue
        base.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".cognate-skill-", dir=base) as temporary:
            stage = Path(temporary)
            if not stage.resolve().is_relative_to(base.resolve()):
                raise CognateError(f"invalid skill staging path: {stage}")
            for relative, content in tree.items():
                atomic_bytes(stage / relative, content)
            os.replace(stage, target)
        created.append(name)
    config = root / ".playwright/cli.config.json"
    if config.exists() and not config.is_file():
        raise CognateError(f"Playwright configuration conflict: {config}")
    if not config.exists():
        atomic_bytes(config, official_playwright["config"])
        config_status = "created"
    else:
        config_status = "preserved"
    return {"created": created, "preserved": preserved,
            "playwright_version": official_playwright["version"], "browser_config": config_status}


def runtime_archive() -> bytes:
    """Build a deterministic, dependency-free CLI archive for installed hooks."""
    if sys.argv[0].lower().endswith(".pyz") and Path(sys.argv[0]).is_file():
        return Path(sys.argv[0]).read_bytes()
    package = Path(__file__).parent
    output = BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        entries = [("__main__.py", b"from cognate_stage1.cli import main\nraise SystemExit(main())\n")]
        entries += [("cognate_stage1/" + path.relative_to(package).as_posix(), path.read_bytes())
                    for path in package.rglob("*") if path.is_file() and "__pycache__" not in path.parts
                    and path.suffix != ".pyc"]
        for name, data in sorted(entries):
            info = zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    return output.getvalue()


def owned_file(path: Path, data: bytes, prior: dict, files: dict) -> None:
    key = str(path)
    wanted = digest(data)
    if path.exists():
        actual = digest(path.read_bytes())
        previous = prior.get("files", {}).get(key)
        if actual != wanted and actual != previous:
            raise CognateError(f"file conflict: {path}")
        if actual != wanted:
            atomic_bytes(path, data)
        if previous:
            files[key] = wanted
        return
    atomic_bytes(path, data)
    files[key] = wanted


def route_value(secret: str) -> dict:
    return {
        "events": ["commit"],
        "secret": secret,
        "toolsets": ["terminal", "file", "skills", "memory"],
        "deliver": "log",
        "prompt": (
            "Cognate commit event for Hermes profile {profile}: repository {repo}, branch {branch}, exact SHA "
            "{commit}, subject {subject}. Use the cognate-stage1-interview skill. "
            "Resolve the repository path in the current OS; read the triggering "
            "commit by SHA, not the current worktree or HEAD."
        ),
    }


def route_text() -> str:
    return config_text(ROUTE)


def hermes_command(profile: str, *args: str) -> list[str]:
    return ["hermes", "-p", profile, *args]


def discover_profiles() -> list[str]:
    if not shutil.which("hermes"):
        return []
    try:
        output = run("hermes", "profile", "list")
    except (CognateError, OSError):
        return []
    names = ["default"]
    for line in output.splitlines():
        match = re.match(r"\s*[◆\s]*([a-z0-9][a-z0-9_-]*)\s{2,}", line)
        if match and match.group(1) not in {"Profile", "Model"}:
            if match.group(1) not in names:
                names.append(match.group(1))
    return names


def profile_home(profile: str) -> Path:
    if profile not in discover_profiles():
        raise CognateError(f"Hermes profile unavailable: {profile}")
    details = run("hermes", "profile", "show", profile)
    match = re.search(r"(?m)^Path:\s*(.+)$", details)
    if not match:
        raise CognateError(f"Hermes did not report a path for profile {profile}")
    return Path(match.group(1).strip()).resolve()


def config_text(key: str, profile: str = "default") -> str:
    try:
        proc = subprocess.run(hermes_command(profile, "config", "get", key),
                              text=True, capture_output=True, encoding="utf-8",
                              errors="replace", timeout=45)
    except subprocess.TimeoutExpired as exc:
        raise CognateError(f"Hermes profile {profile} configuration lookup timed out: {key}") from exc
    result = (proc.stdout or proc.stderr).strip()
    missing = next((line for line in result.splitlines() if line.startswith("Config key not set:")), None)
    if missing:
        return missing
    if proc.returncode:
        raise CognateError(f"Hermes route lookup failed: {result}")
    return result


def route_config(profile: str, key: str = ROUTE) -> dict | None:
    """Read the actual route; Hermes masks secret-shaped values by default."""
    try:
        proc = subprocess.run(hermes_command(profile, "config", "get", "--raw", "--json", key),
                              text=True, capture_output=True, encoding="utf-8",
                              errors="replace", timeout=45)
    except subprocess.TimeoutExpired as exc:
        raise CognateError(f"Hermes profile {profile} route lookup timed out") from exc
    result = (proc.stdout or proc.stderr).strip()
    if any(line.startswith("Config key not set:") for line in result.splitlines()):
        return None
    if proc.returncode:
        raise CognateError(f"Hermes route lookup failed in profile {profile}")
    try:
        route = json.loads(result)
    except ValueError as exc:
        raise CognateError(f"invalid Hermes route in profile {profile}") from exc
    if not isinstance(route, dict):
        raise CognateError(f"invalid Hermes route in profile {profile}")
    return route


@contextmanager
def subscription_lock(path: Path):
    """Use Hermes' lock file protocol when updating its hot-reloaded routes."""
    lock = path.with_name(".webhook_subscriptions.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("a+b") as handle:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def subscriptions(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise CognateError(f"cannot read Hermes subscriptions: {path}") from exc
    if not isinstance(data, dict):
        raise CognateError(f"invalid Hermes subscriptions: {path}")
    return data


def install_subscription(path: Path, name: str, route: dict, prior_owned: bool) -> bool:
    with subscription_lock(path):
        data = subscriptions(path)
        if name in data:
            if data[name] != route:
                raise CognateError(f"Hermes subscription conflict: {name}")
            return prior_owned
        data[name] = route
        atomic_json(path, data)
        if os.name != "nt":
            path.chmod(0o600)
        return True


def remove_subscription(path: Path, name: str, route: dict) -> None:
    with subscription_lock(path):
        data = subscriptions(path)
        if data.get(name) != route:
            raise CognateError(f"Hermes subscription changed: {name}")
        del data[name]
        atomic_json(path, data)
        if os.name != "nt":
            path.chmod(0o600)


def webhook_url(profile: str, profile_port: int, route_name: str = "cognate-commit-review") -> str:
    """Address a named profile through Hermes' shared listener when multiplexed."""
    port = profile_port
    prefix = ""
    if profile != "default" and config_text("gateway.multiplex_profiles", "default") == "true":
        raw_port = config_text("platforms.webhook.extra.port", "default")
        if raw_port.startswith("Config key not set:"):
            raw_port = "8644"
        try:
            port = int(raw_port)
        except ValueError as exc:
            raise CognateError(f"invalid Hermes default webhook port: {raw_port}") from exc
        if not 1 <= port <= 65535:
            raise CognateError(f"invalid Hermes default webhook port: {port}")
        prefix = f"/p/{profile}"
    return f"http://127.0.0.1:{port}{prefix}/webhooks/{route_name}"


def install_global(_: argparse.Namespace) -> dict:
    home = state_home()
    manifest_path = home / "runtime.json"
    prior = read_json(manifest_path) if manifest_path.exists() else {}
    legacy_path = home / "install.json"
    if not prior and legacy_path.exists():
        legacy = read_json(legacy_path)
        prior = {"files": {str(home / "cognate.pyz"): legacy.get("files", {}).get(str(home / "cognate.pyz"))}}
    home.mkdir(parents=True, exist_ok=True)
    data = runtime_archive()
    owned_file(home / "cognate.pyz", data, prior, {})
    atomic_json(manifest_path, {"files": {str(home / "cognate.pyz"): digest(data)}})
    return {"installed": True, "cli": f"{sys.executable} {home / 'cognate.pyz'}",
            "agents": "selected at init", "hermes": "selected at init"}


def install_agents(root: Path, choice: str, gitdir: Path) -> dict:
    result = {"mode": choice, "created": [], "preserved": [], "archived": []}
    if choice == "none":
        return result
    if choice == "global" and not shutil.which("opencode"):
        raise CognateError("OpenCode is missing from PATH for global agent installation")
    directory = root / ".opencode/agents" if choice == "local" else opencode_agents()
    archive = (gitdir / "cognate" if choice == "local" else state_home()) / "retired-agents"
    if directory.is_symlink() or (choice == "local" and directory.parent.is_symlink()):
        raise CognateError(f"refusing to migrate through a linked agent directory: {directory}")
    for role in ROLE_NAMES:
        path = directory / f"{role}.md"
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise CognateError(f"agent file conflict: {path}")

    # Save every recognized predecessor outside OpenCode discovery before
    # replacing the colliding implementer or retiring any other prompt.
    previous = previous_snapshots(directory)
    for role, data in previous.items():
        backup = archive / digest(data) / f"{role}.md"
        if backup.exists():
            if backup.read_bytes() != data:
                raise CognateError(f"agent backup conflict: {backup}")
        else:
            atomic_bytes(backup, data)
        result["archived"].append(str(backup))
    for role in ROLE_NAMES:
        path = directory / f"{role}.md"
        if path.exists() and role not in previous:
            result["preserved"].append(str(path))
            continue
        if role in previous and path.read_bytes() != previous[role]:
            raise CognateError(f"agent changed during migration: {path}")
        atomic_bytes(path, carry_model(role, asset(f"opencode/{role}.md"), previous))
        result["created"].append(str(path))
    for role, data in previous.items():
        if role not in ROLE_NAMES:
            path = directory / f"{role}.md"
            if path.read_bytes() != data:
                raise CognateError(f"agent changed during migration: {path}")
            path.unlink()
    return result


def install_profile(profile: str) -> dict:
    home = profile_home(profile)
    manifest_path = state_home() / "profiles" / f"{profile}.json"
    prior = read_json(manifest_path) if manifest_path.exists() else {}
    legacy_path = state_home() / "install.json"
    legacy = read_json(legacy_path) if legacy_path.exists() else {}
    secret = prior.get("secret") or (legacy.get("secret") if profile == "default" else None) or secrets.token_hex(32)
    destinations = [
        (home / "skills/workflow/cognate-stage1-interview/SKILL.md", "hermes/cognate-interview/SKILL.md"),
        (home / "skills/workflow/cognate-stage1-review-state/SKILL.md", "hermes/cognate-review-state/SKILL.md"),
    ]
    files = {}
    for path, relative in destinations:
        wanted = asset(relative)
        legacy_copy = hermes_home() / path.relative_to(home)
        previous = (prior.get("files", {}).get(str(path)) or
                    legacy.get("files", {}).get(str(legacy_copy)))
        if path.exists() and digest(path.read_bytes()) not in (digest(wanted), previous):
            raise CognateError(f"Hermes skill conflict: {path}")
    current = route_config(profile)
    if current is not None and current != route_value(secret):
        raise CognateError(f"Hermes route conflict in profile {profile}")
    port = config_text("platforms.webhook.extra.port", profile)
    port_missing = port.startswith("Config key not set:")
    if port_missing:
        port = "8644"
    enabled = config_text("platforms.webhook.enabled", profile)
    try:
        number = int(port)
    except ValueError as exc:
        raise CognateError(f"invalid Hermes webhook port for {profile}: {port}") from exc
    if not 1 <= number <= 65535:
        raise CognateError(f"invalid Hermes webhook port for {profile}: {number}")
    for path, relative in destinations:
        legacy_copy = hermes_home() / path.relative_to(home)
        previous = (prior.get("files", {}).get(str(path)) or
                    legacy.get("files", {}).get(str(legacy_copy)))
        owned_file(path, asset(relative), {"files": {str(path): previous} if previous else {}}, files)
    restore = dict(prior.get("config_restore", {}))
    if port_missing:
        run(*hermes_command(profile, "config", "set", "platforms.webhook.extra.port", port))
        restore.setdefault("platforms.webhook.extra.port", None)
    if enabled != "true":
        run(*hermes_command(profile, "config", "set", "platforms.webhook.enabled", "true"))
        restore.setdefault("platforms.webhook.enabled", None if enabled.startswith("Config key not set:") else enabled)
    if current is None:
        run(*hermes_command(profile, "config", "set", "--force", ROUTE, json.dumps(route_value(secret))))
    installed = route_config(profile)
    if installed != route_value(secret):
        raise CognateError(f"Hermes route changed in profile {profile}")
    subscription_name = None
    subscription_path = None
    subscription_owned = False
    if profile != "default" and config_text("gateway.multiplex_profiles", "default") == "true":
        if config_text("platforms.webhook.enabled", "default") != "true":
            raise CognateError("Hermes default-profile webhook must be enabled for multiplexed interviews")
        subscription_name = f"cognate-commit-review-{profile}"
        subscription_path = profile_home("default") / "webhook_subscriptions.json"
        if route_config("default", f"{ROUTE}-{profile}") is not None:
            raise CognateError(f"Hermes static route conflict: {subscription_name}")
        scoped_route = {**route_value(secret), "profile": profile}
        prior_owned = (prior.get("subscription_name") == subscription_name and
                       prior.get("subscription_path") == str(subscription_path) and
                       prior.get("subscription_owned") is True)
        subscription_owned = install_subscription(subscription_path, subscription_name,
                                                  scoped_route, prior_owned)
    elif prior.get("subscription_name"):
        raise CognateError(f"Hermes gateway topology changed for profile {profile}; preserve the existing subscription")
    url = os.environ.get("COGNATE_HERMES_URL") or webhook_url(profile, number, subscription_name or "cognate-commit-review")
    atomic_json(manifest_path, {"profile": profile, "secret": secret, "url": url,
                                "home": str(home),
                                "files": files, "route_hash": digest(json.dumps(installed, sort_keys=True).encode()),
                                "config_restore": restore,
                                "subscription_name": subscription_name,
                                "subscription_path": str(subscription_path) if subscription_path else None,
                                "subscription_owned": subscription_owned})
    return {"profile": profile, "url": url, "skills": 2}


def repo_info(path: Path) -> tuple[Path, Path]:
    root = Path(run("git", "rev-parse", "--show-toplevel", cwd=path)).resolve()
    gitdir_text = run("git", "rev-parse", "--absolute-git-dir", cwd=root)
    return root, Path(gitdir_text).resolve()


def current_sha(root: Path, ref: str) -> str:
    sha = run("git", "rev-parse", "--verify", f"{ref}^{{commit}}", cwd=root)
    if len(sha) != 40 or any(c not in "0123456789abcdef" for c in sha):
        raise CognateError(f"invalid commit SHA returned for {ref}")
    return sha


def hook_text(original: Path | None, runtime_path: Path) -> bytes:
    exe = shlex.quote(Path(sys.executable).as_posix())
    runtime = shlex.quote(runtime_path.as_posix())
    lines = ["#!/bin/sh", MARK, "status=0"]
    if original:
        lines.append(f"{shlex.quote(original.as_posix())} \"$@\" || status=$?")
    lines += [f"{exe} {runtime} review-trigger HEAD >/dev/null 2>&1 || :", "exit \"$status\"", ""]
    return "\n".join(lines).encode()


def init_repo(args: argparse.Namespace) -> dict:
    root, gitdir = repo_info(Path(args.repo).resolve())
    settings_path = gitdir / "cognate/settings.json"
    settings = read_json(settings_path) if settings_path.exists() else {}
    prior_path = gitdir / "cognate/install.json"
    prior = read_json(prior_path) if prior_path.exists() else {}
    capture = getattr(args, "decisions", False) or settings.get("decisions", False)
    interactive = sys.stdin.isatty() and not getattr(args, "non_interactive", False)
    if (prior.get("hook_hash") and not settings and not interactive and
            getattr(args, "hermes_profile", None) is None and
            getattr(args, "interviews", None) is None):
        raise CognateError("legacy repository needs a Hermes choice: re-run init with --hermes-profile NAME --interviews, or --no-interviews")
    agent_mode = getattr(args, "agents", None) or settings.get("agents")
    if capture and agent_mode == "none":
        raise CognateError("decision capture requires --agents local or --agents global")
    if not agent_mode and interactive and not capture:
        answer = input("OpenCode agents [local/global/none] (local): ").strip().lower()
        agent_mode = answer or "local"
    agent_mode = agent_mode or "local"
    if agent_mode not in ("local", "global", "none"):
        raise CognateError(f"invalid agent selection: {agent_mode}")
    profiles = discover_profiles()
    profile = getattr(args, "hermes_profile", None)
    if profile is None:
        profile = settings.get("hermes_profile")
    if profile is None and interactive and not capture:
        print("Hermes profiles: " + (", ".join(profiles) if profiles else "none available"))
        profile = input("Interview profile (blank disables interviews): ").strip() or None
    if profile and profile not in profiles:
        raise CognateError(f"Hermes profile unavailable: {profile}; available: {', '.join(profiles)}")
    requested_interviews = getattr(args, "interviews", None)
    interviews = (requested_interviews if requested_interviews is not None else
                  settings.get("interviews", bool(profile)))
    if interactive and requested_interviews is None and "interviews" not in settings and profile:
        interviews = input("Enable post-commit interviews? [Y/n]: ").strip().lower() not in ("n", "no")
    if interviews and not profile:
        raise CognateError("interviews require --hermes-profile (or select one interactively)")
    requested_provenance = getattr(args, "provenance", None)
    provenance = requested_provenance if requested_provenance is not None else settings.get("provenance", True)
    if interactive and not capture and requested_provenance is None and "provenance" not in settings:
        provenance = input("Enable AI provenance tracking? [Y/n]: ").strip().lower() not in ("n", "no")
    if not provenance and (agent_mode != "none" or
                           any((root / ".opencode/agents" / f"{role}.md").exists() for role in ROLE_NAMES) or
                           any((opencode_agents() / f"{role}.md").exists() for role in ROLE_NAMES)):
        raise CognateError("AI provenance cannot be disabled while Cognate code-writing agents are available")
    hookspath = subprocess.run(["git", "config", "--get", "core.hooksPath"], cwd=root, capture_output=True, text=True)
    needs_hook = interviews or capture
    if needs_hook and hookspath.returncode == 0 and hookspath.stdout.strip():
        raise CognateError("core.hooksPath is set; shared or external hook directories need a separate integration plan")
    if capture and (gitdir / "commondir").exists():
        raise CognateError("shared Git worktree hooks are unsupported; initialize the primary checkout")
    hook = gitdir / "hooks/post-commit"
    backup = gitdir / "hooks/post-commit.cognate-original"
    manifest_path = prior_path
    repo_files = [
        (root / ".cognate/cognate.py", "repo/launcher.py"),
        (root / ".cognate/intent-store/client.py", "repo/intent-store/client.py"),
        (root / ".cognate/intent-store/pending_dumps.py", "repo/intent-store/pending_dumps.py"),
        (root / ".cognate/intent-store/API.md", "repo/intent-store/API.md"),
        (root / ".opencode/command/intent-dump.md", "repo/intent-dump.md"),
    ]
    if capture:
        repo_files.append((root / ".opencode/plugins/cognate.js", "opencode/cognate.js"))
    runtime_path = gitdir / "cognate/cognate.pyz"
    runtime_data = runtime_archive()
    for path, relative in repo_files:
        if path.exists() and digest(path.read_bytes()) not in (
                digest(asset(relative)), prior.get("files", {}).get(str(path))):
            raise CognateError(f"file conflict: {path}")
    if runtime_path.exists() and digest(runtime_path.read_bytes()) not in (
            digest(runtime_data), prior.get("files", {}).get(str(runtime_path))):
        raise CognateError(f"runtime conflict: {runtime_path}")
    managed_hook = prior.get("hook_hash")
    if needs_hook and backup.exists() and not managed_hook:
        raise CognateError(f"hook backup conflict: {backup}")
    if needs_hook and hook.exists() and not managed_hook and MARK.encode() in hook.read_bytes():
        raise CognateError(f"unmanaged Cognate hook conflict: {hook}")
    if needs_hook and hook.exists() and managed_hook and digest(hook.read_bytes()) != managed_hook:
        raise CognateError(f"installed hook was edited: {hook}")
    if needs_hook and prior.get("original_hook") and not backup.exists():
        raise CognateError(f"original hook missing: {backup}")
    if not capture:
        with tempfile.TemporaryDirectory(prefix="cognate-playwright-") as temporary:
            playwright = provision_playwright(Path(temporary))
        for name in (*bundled_skills(), "playwright-cli"):
            target = root / ".agents/skills" / name
            if target.exists() and (not target.is_dir() or not (target / "SKILL.md").is_file()):
                raise CognateError(f"project skill conflict: {target}")
        browser_config = root / ".playwright/cli.config.json"
        if browser_config.exists() and not browser_config.is_file():
            raise CognateError(f"Playwright configuration conflict: {browser_config}")
    exclude = gitdir / "info/exclude"
    existing = exclude.read_bytes() if exclude.exists() else b""
    old_block = prior.get("exclude_block", "").encode()
    profile_result = install_profile(profile) if interviews else None
    agent_result = install_agents(root, agent_mode, gitdir)
    skill_result = None if capture else install_skill_snapshots(root, playwright)
    original = backup if backup.exists() else None
    if needs_hook and hook.exists() and not managed_hook:
        backup.parent.mkdir(parents=True, exist_ok=True)
        atomic_bytes(backup, hook.read_bytes())
        shutil.copymode(hook, backup)
        original = backup
    files: dict[str, str] = {}
    for path, relative in repo_files:
        owned_file(path, asset(relative), prior, files)
    owned_file(runtime_path, runtime_data, prior, files)
    if needs_hook:
        hook_data = hook_text(original, runtime_path)
        atomic_bytes(hook, hook_data)
        hook.chmod(0o755)
    else:
        hook_data = None
    review = gitdir / "cognate/review-state.json"
    if not review.exists():
        legacy_review = root / ".cognate/review-state.json"
        if legacy_review.exists():
            atomic_bytes(review, legacy_review.read_bytes())
        else:
            head = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=root, capture_output=True, text=True)
            atomic_json(review, {"reviewed_through": head.stdout.strip() if head.returncode == 0 else None,
                                 "session_id": None, "skipped": []})
    old_pending = root / ".cognate/intent-store/pending-dumps"
    new_pending = gitdir / "cognate/pending-dumps.json"
    if old_pending.is_dir() and not new_pending.exists():
        legacy_entries = []
        for path in old_pending.glob("*.json"):
            entries = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(entries, list):
                raise CognateError(f"invalid legacy pending dumps: {path}")
            legacy_entries.extend(entries)
        if legacy_entries:
            atomic_json(new_pending, legacy_entries)
    if old_block and old_block in existing:
        atomic_bytes(exclude, existing.replace(old_block, b"", 1))
    atomic_json(settings_path, {"agents": agent_mode, "hermes_profile": profile,
                                "decisions": capture, "paused": settings.get("paused", False),
                                "interviews": bool(interviews), "provenance": bool(provenance)})
    atomic_json(manifest_path, {"files": files, "hook_hash": digest(hook_data) if hook_data else prior.get("hook_hash"),
                                "original_hook": bool(original), "exclude_block": ""})
    return {"initialized": str(root), "hook": str(hook) if needs_hook else None,
            "decisions": capture, "paused": settings.get("paused", False),
            "previous_hook_preserved": bool(original), "agents": agent_result,
            "skills": skill_result, "hermes": profile_result, "provenance": bool(provenance)}


def deliver_event(event: dict, profile: str | None) -> tuple[bool, str]:
    if not profile:
        return False, "no Hermes profile selected"
    manifest_path = state_home() / "profiles" / f"{profile}.json"
    if not manifest_path.exists():
        return False, "global Cognate installation missing"
    manifest = read_json(manifest_path)
    if manifest.get("profile", profile) != profile:
        return False, f"Hermes profile manifest mismatch: {profile}"
    body = json.dumps(event, separators=(",", ":")).encode()
    signature = hmac.new(manifest["secret"].encode(), body, hashlib.sha256).hexdigest()
    request = Request(manifest["url"], body, method="POST", headers={
        "Content-Type": "application/json", "X-GitHub-Event": "commit",
        "X-GitHub-Delivery": event["commit"],
        "X-Hub-Signature-256": f"sha256={signature}"})
    try:
        with urlopen(request, timeout=3) as response:
            if response.status == 202:
                return True, "accepted"
            if response.status == 200:
                try:
                    result = json.load(response)
                except (ValueError, OSError):
                    result = {}
                if result.get("status") == "duplicate" and result.get("delivery_id") == event["commit"]:
                    return True, "already accepted"
            return False, f"HTTP {response.status}"
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        return False, str(exc)


def start_interview_watcher(root: Path, sha: str, profile: str | None) -> bool:
    """Retry transient delivery failures and open the finished Hermes session on Windows."""
    if os.name != "nt" or not profile:
        return False
    manifest_path = state_home() / "profiles" / f"{profile}.json"
    if not manifest_path.exists() or not read_json(manifest_path).get("home"):
        return False
    runtime = Path(sys.argv[0]).resolve()
    if not runtime.is_file():
        return False
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    try:
        subprocess.Popen([sys.executable, str(runtime), "watch-interview", sha, "--repo", str(root)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=creationflags, close_fds=True)
    except OSError:
        return False
    return True


def completed_interview_session(database: Path, sha: str) -> str | None:
    """Find the exact webhook delivery after Hermes has saved a final reply."""
    if not database.exists():
        return None
    chat_id = f"webhook:cognate-commit-review:{sha}"
    try:
        with closing(sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True, timeout=1)) as connection:
            row = connection.execute(
                "SELECT id FROM sessions WHERE chat_id=? ORDER BY started_at DESC LIMIT 1",
                (chat_id,)).fetchone()
            if row and connection.execute(
                    "SELECT 1 FROM messages WHERE session_id=? AND role='assistant' "
                "AND content IS NOT NULL AND content<>'' AND finish_reason='stop' LIMIT 1",
                (row[0],)).fetchone():
                return row[0]
    except sqlite3.Error:
        return None
    return None


def watch_interview(args: argparse.Namespace) -> dict:
    root, gitdir = repo_info(Path(args.repo).resolve())
    sha = current_sha(root, args.sha)
    settings = read_json(gitdir / "cognate/settings.json")
    profile = settings.get("hermes_profile")
    manifest_path = state_home() / "profiles" / f"{profile}.json"
    if not settings.get("interviews") or not manifest_path.exists():
        return {"watched": False}
    manifest = read_json(manifest_path)
    queue_path = gitdir / "cognate/queue" / f"{sha}.json"
    for delay in (2, 4, 8, 16):
        if not queue_path.exists():
            break
        time.sleep(delay)
        if not queue_path.exists():
            break
        event = read_json(queue_path)
        ok, _ = deliver_event(event, profile)
        if ok:
            queue_path.unlink(missing_ok=True)
            break
    if queue_path.exists():
        return {"watched": False, "queued": True}
    home = manifest.get("home")
    if os.name != "nt" or not home:
        return {"watched": False, "delivered": True}
    database = Path(home) / "state.db"
    for _ in range(180):
        session_id = completed_interview_session(database, sha)
        if session_id:
            try:
                os.startfile(f"hermes://open/{session_id}")
            except OSError:
                return {"watched": False, "delivered": True, "session_id": session_id}
            return {"watched": True, "session_id": session_id}
        time.sleep(2)
    return {"watched": False, "delivered": True, "reason": "Hermes session did not finish"}


def session_id(_: argparse.Namespace) -> dict:
    """Expose Hermes' inherited session ID without a shell script or inline code."""
    return {"session_id": os.environ.get("HERMES_SESSION_ID") or None}


def desktop_url_handler_available() -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"hermes\shell\open\command") as key:
            return bool(winreg.QueryValueEx(key, None)[0])
    except OSError:
        return False


def decision_command(args: argparse.Namespace) -> dict | str:
    root, gitdir = repo_info(Path(args.repo).resolve())
    path = gitdir / "cognate/settings.json"
    settings = read_json(path) if path.is_file() else {}
    if not settings.get("decisions"):
        raise CognateError("decision capture requires init --decisions")
    if args.action in ("pause", "resume"):
        settings["paused"] = args.action == "pause"
        atomic_json(path, settings)
        return {"paused": settings["paused"]}
    if args.action == "record":
        if settings.get("paused"):
            return {"paused": True}
        payload = json.loads(sys.stdin.buffer.read(65537).decode("utf-8"))
        if not isinstance(payload, dict):
            raise CognateError("expected one JSON event")
        return decisions.record(root, gitdir, payload)
    sha = current_sha(root, args.commit) if args.commit else None
    items = decisions.read(gitdir, args.session, sha)
    if args.markdown:
        return decisions.markdown(items, sha)
    return {"commit": sha, "paused": settings.get("paused", False), "topics": items}


def review_trigger(args: argparse.Namespace) -> dict:
    root, gitdir = repo_info(Path(args.repo).resolve())
    sha = current_sha(root, args.ref)
    settings_path = gitdir / "cognate/settings.json"
    settings = read_json(settings_path) if settings_path.exists() else {}
    result = {"commit": sha}
    if settings.get("decisions") and not settings.get("paused"):
        try:
            result["decisions"] = decisions.reconcile(root, gitdir, sha)
        except (OSError, ValueError, sqlite3.Error) as exc:
            # A busy local database must not prevent delivery to Hermes.
            result["decisions"] = {"error": str(exc)}
    if not settings.get("interviews", bool(settings.get("hermes_profile"))):
        return {**result, "delivered": False, "queued": False, "disabled": True}
    provenance = (contribution_store.reconcile(root, gitdir, sha)
                  if settings.get("provenance", True) else {"matched": [], "disabled": True})
    branch = subprocess.run(["git", "symbolic-ref", "--quiet", "--short", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()
    subject = run("git", "show", "-s", "--format=%s", sha, cwd=root)
    event = {"repo": str(root), "commit": sha, "branch": branch, "subject": subject,
             "profile": settings.get("hermes_profile")}
    if result.get("decisions", {}).get("matched"):
        event["decision_matches"] = len(result["decisions"]["matched"])
    queue = gitdir / "cognate/queue"
    path = queue / f"{sha}.json"
    if not path.exists():
        atomic_json(path, event)
    delivered, detail = deliver_event(event, settings.get("hermes_profile"))
    if delivered:
        path.unlink(missing_ok=True)
    watching = start_interview_watcher(root, sha, settings.get("hermes_profile"))
    return {**result, "delivered": delivered, "queued": not delivered,
            "detail": detail, "desktop_watcher": watching, "provenance": provenance}


def retry_repo(args: argparse.Namespace) -> dict:
    root, gitdir = repo_info(Path(args.repo).resolve())
    settings_path = gitdir / "cognate/settings.json"
    settings = read_json(settings_path) if settings_path.exists() else {}
    queue = gitdir / "cognate/queue"
    sent = 0
    failed = []
    for path in sorted(queue.glob("*.json")) if queue.exists() else []:
        event = read_json(path)
        ok, detail = deliver_event(event, settings.get("hermes_profile"))
        if ok:
            path.unlink()
            sent += 1
            start_interview_watcher(root, event["commit"], settings.get("hermes_profile"))
        else:
            failed.append({"file": path.name, "reason": detail})
    return {"delivered": sent, "pending": len(failed), "failures": failed}


def intent_dump(args: argparse.Namespace) -> dict:
    root, _ = repo_info(Path(args.repo).resolve())
    script = root / ".cognate/intent-store/pending_dumps.py"
    if not script.exists():
        raise CognateError("repository is not initialized: pending_dumps.py missing")
    branch = subprocess.run(["git", "symbolic-ref", "--quiet", "--short", "HEAD"], cwd=root,
                            text=True, capture_output=True).stdout.strip()
    command = [sys.executable, str(script), "add", "--repo", str(root), "--branch", branch,
               "--source", args.source, "--summary", args.summary, "--file", args.file]
    if args.file == "-":
        body = sys.stdin.read()
        if not body.strip():
            raise CognateError("empty intent dump")
        proc = subprocess.run(command, cwd=root, input=body, text=True, capture_output=True)
        if proc.returncode:
            raise CognateError(proc.stderr.strip() or proc.stdout.strip())
        result = proc.stdout
    else:
        result = run(*command, cwd=root)
    return json.loads(result)


def contribution_add(args: argparse.Namespace) -> dict:
    root, gitdir = repo_info(Path(args.repo).resolve())
    settings_path = gitdir / "cognate/settings.json"
    if not settings_path.exists() or not read_json(settings_path).get("provenance", True):
        raise CognateError("AI provenance tracking is disabled or repository is not initialized")
    if args.architecture_owner == "ai" and args.decision:
        if not (root / ".cognate/architecture/records" / f"{args.decision}.md").exists():
            raise CognateError(f"AI architecture record missing: {args.decision}")
    elif args.architecture_owner == "ai":
        raise CognateError("AI-owned architecture requires --decision")
    return contribution_store.add_contribution(root, gitdir, owner=args.architecture_owner,
                                               role=args.role,
                                               decision=args.decision, intent=args.intent,
                                               files=[part.strip() for part in args.files.split(",")],
                                               record_id=getattr(args, "id", None))


def architecture_put(args: argparse.Namespace) -> dict:
    root, gitdir = repo_info(Path(args.repo).resolve())
    if not (gitdir / "cognate/install.json").exists():
        raise CognateError("repository is not initialized")
    body = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
    return contribution_store.architecture_put(root, args.id, body)


def configure_hermes(args: argparse.Namespace) -> dict:
    root, gitdir = repo_info(Path(args.repo).resolve())
    path = gitdir / "cognate/settings.json"
    if not path.exists():
        raise CognateError("repository is not initialized")
    settings = read_json(path)
    profiles = discover_profiles()
    profile = args.profile if args.profile is not None else (settings.get("hermes_profile") if args.disable else None)
    if not args.disable and profile is None and sys.stdin.isatty():
        print("Hermes profiles: " + (", ".join(profiles) if profiles else "none available"))
        profile = input("Interview profile (blank disables interviews): ").strip() or None
    if profile and profile not in profiles:
        raise CognateError(f"Hermes profile unavailable: {profile}; available: {', '.join(profiles)}")
    if not args.disable and not profile:
        raise CognateError("choose --profile or --disable")
    if not args.disable:
        init_repo(argparse.Namespace(repo=str(root), agents=settings.get("agents", "local"),
                                     hermes_profile=profile, interviews=True,
                                     provenance=settings.get("provenance", True), non_interactive=True))
    else:
        settings["hermes_profile"] = profile
        settings["interviews"] = False
        atomic_json(path, settings)
    return {"repo": str(root), "hermes_profile": profile, "interviews": not args.disable}


def doctor(args: argparse.Namespace) -> dict:
    findings = []
    for name in ("git", "python"):
        if not shutil.which(name):
            findings.append(f"missing dependency: {name}")
    global_manifest = state_home() / "runtime.json"
    if not global_manifest.exists() and not args.repo:
        findings.append("global Cognate installation missing")
    elif global_manifest.exists():
        manifest = read_json(global_manifest)
        for name, checksum in manifest.get("files", {}).items():
            path = Path(name)
            if not path.exists() or digest(path.read_bytes()) != checksum:
                findings.append(f"global file missing or changed: {path}")
    if args.repo:
        root, gitdir = repo_info(Path(args.repo).resolve())
        repo_manifest = gitdir / "cognate/install.json"
        if not repo_manifest.exists():
            findings.append("repository not initialized")
        else:
            installed = read_json(repo_manifest)
            settings_path = gitdir / "cognate/settings.json"
            settings = read_json(settings_path) if settings_path.exists() else {}
            if not settings:
                findings.append("legacy repository settings missing; re-run init and choose a Hermes profile")
            if settings.get("interviews") or settings.get("decisions"):
                hook = gitdir / "hooks/post-commit"
                if not hook.exists() or digest(hook.read_bytes()) != installed.get("hook_hash"):
                    findings.append(f"post-commit hook missing or changed: {hook}")
            if settings.get("interviews"):
                profile = settings.get("hermes_profile")
                if not shutil.which("hermes"):
                    findings.append("missing dependency: hermes")
                elif profile not in discover_profiles():
                    findings.append(f"Hermes profile unavailable: {profile}")
                else:
                    profile_manifest = state_home() / "profiles" / f"{profile}.json"
                    if not profile_manifest.exists():
                        findings.append(f"Hermes profile integration missing: {profile}")
                    else:
                        profile_state = read_json(profile_manifest)
                        if os.name == "nt" and not desktop_url_handler_available():
                            findings.append("Hermes Desktop URL handler is missing; interviews will stay in Hermes sessions")
                        if route_config(profile) != route_value(profile_state["secret"]):
                            findings.append(f"Hermes route missing or changed in profile {profile}")
                        if profile_state.get("subscription_name"):
                            subscription_path = Path(profile_state["subscription_path"])
                            scoped_route = {**route_value(profile_state["secret"]), "profile": profile}
                            if subscriptions(subscription_path).get(profile_state["subscription_name"]) != scoped_route:
                                findings.append(f"Hermes subscription missing or changed in profile {profile}")
                        if config_text("platforms.webhook.enabled", profile) != "true":
                            findings.append(f"Hermes webhook disabled in profile {profile}")
                        try:
                            status = subprocess.run(hermes_command(profile, "gateway", "status"),
                                                    text=True, capture_output=True, encoding="utf-8",
                                                    errors="replace", timeout=45)
                            if "not running" in (status.stdout + status.stderr).lower():
                                findings.append(f"Hermes gateway is not running for profile {profile}")
                        except subprocess.TimeoutExpired:
                            findings.append(f"Hermes gateway status timed out for profile {profile}")
                        url = profile_state.get("url", "")
                        if url:
                            parts = urlsplit(url)
                            health = urlunsplit((parts.scheme, parts.netloc, "/health", "", ""))
                            try:
                                with urlopen(health, timeout=2) as response:
                                    if response.status != 200:
                                        findings.append(f"Hermes gateway health returned HTTP {response.status}")
                            except (HTTPError, URLError, TimeoutError, OSError) as exc:
                                findings.append(f"Hermes gateway unavailable for profile {profile}: {exc}")
            if settings.get("agents") != "none" and not shutil.which("opencode"):
                findings.append("missing dependency: opencode")
            if settings.get("agents") in ("local", "global"):
                agent_dir = root / ".opencode/agents" if settings["agents"] == "local" else opencode_agents()
                for name in previous_snapshots(agent_dir):
                    findings.append(f"retired Cognate agent: {name}; re-run init")
                for role in ROLE_NAMES:
                    if not (agent_dir / f"{role}.md").is_file():
                        findings.append(f"missing Cognate role: {role}")
            if settings.get("decisions"):
                if not (root / ".opencode/plugins/cognate.js").is_file():
                    findings.append("missing decision plugin")
            else:
                if not shutil.which("node") or not shutil.which("npm"):
                    findings.append("missing dependency: Node.js 20+ and npm for Playwright CLI")
                if not shutil.which("playwright-cli"):
                    findings.append("missing dependency: playwright-cli; re-run cognate init")
                for skill_name in (*bundled_skills(), "playwright-cli"):
                    skill = root / ".agents/skills" / skill_name / "SKILL.md"
                    if not skill.is_file():
                        findings.append(f"project skill missing: {skill}")
                if not (root / ".playwright/cli.config.json").is_file():
                    findings.append("Playwright browser configuration missing; re-run cognate init")
            for name, checksum in installed.get("files", {}).items():
                path = Path(name)
                if not path.exists() or digest(path.read_bytes()) != checksum:
                    findings.append(f"repository file missing or changed: {path}")
        queue = gitdir / "cognate/queue"
        pending = len(list(queue.glob("*.json"))) if queue.exists() else 0
        if pending:
            findings.append(f"{pending} commit event(s) queued; run cognate retry")
    else:
        root, pending = None, None
    return {"ok": not findings, "findings": findings, "repo": str(root) if root else None, "queued_commits": pending}


def uninstall_repo(args: argparse.Namespace) -> dict:
    root, gitdir = repo_info(Path(args.repo).resolve())
    manifest_path = gitdir / "cognate/install.json"
    if not manifest_path.exists():
        return {"uninstalled": False, "reason": "repository not initialized"}
    manifest = read_json(manifest_path)
    hook = gitdir / "hooks/post-commit"
    if manifest.get("hook_hash") and (not hook.exists() or digest(hook.read_bytes()) != manifest["hook_hash"]):
        raise CognateError(f"hook changed; refusing to overwrite: {hook}")
    for name, checksum in manifest.get("files", {}).items():
        path = Path(name)
        if path.exists() and digest(path.read_bytes()) != checksum:
            raise CognateError(f"owned file changed; refusing to remove: {path}")
    backup = gitdir / "hooks/post-commit.cognate-original"
    if manifest.get("original_hook"):
        if not backup.exists():
            raise CognateError(f"original hook missing: {backup}")
        atomic_bytes(hook, backup.read_bytes())
        shutil.copymode(backup, hook)
        backup.unlink()
    elif manifest.get("hook_hash"):
        hook.unlink()
    for name in manifest.get("files", {}):
        Path(name).unlink(missing_ok=True)
    exclude = gitdir / "info/exclude"
    block = manifest["exclude_block"].encode()
    if block and exclude.exists() and block in exclude.read_bytes():
        atomic_bytes(exclude, exclude.read_bytes().replace(block, b"", 1))
    manifest_path.unlink()
    (gitdir / "cognate/settings.json").unlink(missing_ok=True)
    return {"uninstalled": str(root), "records_and_queue_preserved": True}


def uninstall_global(_: argparse.Namespace) -> dict:
    home = state_home()
    runtime_path = home / "runtime.json"
    runtime = read_json(runtime_path) if runtime_path.exists() else {}
    legacy_path = home / "install.json"
    legacy = read_json(legacy_path) if legacy_path.exists() else {}
    profile_manifests = [(path, read_json(path)) for path in sorted((home / "profiles").glob("*.json"))]
    transferred = {name for _, state in profile_manifests for name in state.get("files", {})}
    runtime_files = set(runtime.get("files", {}))
    for state in [runtime, *[data for _, data in profile_manifests]]:
        for name, checksum in state.get("files", {}).items():
            path = Path(name)
            if path.exists() and digest(path.read_bytes()) != checksum:
                raise CognateError(f"owned file changed; refusing to remove: {path}")
    for name, checksum in legacy.get("files", {}).items():
        if name in transferred or name in runtime_files:
            continue
        path = Path(name)
        if path.exists() and digest(path.read_bytes()) != checksum:
            raise CognateError(f"legacy owned file changed; refusing to remove: {path}")
    profile_names = {data["profile"] for _, data in profile_manifests}
    for _, state in profile_manifests:
        profile = state["profile"]
        if route_config(profile) != route_value(state["secret"]):
            raise CognateError(f"Hermes route changed in profile {profile}; refusing removal")
        if state.get("subscription_name"):
            subscription_path = Path(state["subscription_path"])
            scoped_route = {**route_value(state["secret"]), "profile": profile}
            if subscriptions(subscription_path).get(state["subscription_name"]) != scoped_route:
                raise CognateError(f"Hermes subscription changed in profile {profile}; refusing removal")
        for key in state.get("config_restore", {}):
            expected = "true" if key.endswith("enabled") else "8644"
            if config_text(key, profile) != expected:
                raise CognateError(f"Hermes setting changed in profile {profile}: {key}")
    if legacy.get("route_owned") and "default" not in profile_names:
        current = config_text(ROUTE, "default")
        if (f"secret: {legacy['secret']}" not in current or
                digest(current.encode()) != legacy.get("route_hash")):
            raise CognateError("legacy Hermes route changed; refusing removal")
    for key in legacy.get("config_restore", {}):
        expected = "true" if key.endswith("enabled") else "8644"
        if config_text(key, "default") != expected:
            raise CognateError(f"legacy Hermes setting changed: {key}")
    for path, state in profile_manifests:
        profile = state["profile"]
        if state.get("subscription_name") and state.get("subscription_owned"):
            remove_subscription(Path(state["subscription_path"]), state["subscription_name"],
                                {**route_value(state["secret"]), "profile": profile})
        run(*hermes_command(profile, "config", "unset", ROUTE))
        for key, previous in state.get("config_restore", {}).items():
            if previous is None:
                run(*hermes_command(profile, "config", "unset", key))
            else:
                run(*hermes_command(profile, "config", "set", key, previous))
        for name in state.get("files", {}):
            Path(name).unlink(missing_ok=True)
        path.unlink()
    if legacy.get("route_owned") and "default" not in profile_names:
        run(*hermes_command("default", "config", "unset", ROUTE))
    for key, previous in legacy.get("config_restore", {}).items():
        if previous is None:
            run(*hermes_command("default", "config", "unset", key))
        else:
            run(*hermes_command("default", "config", "set", key, previous))
    for name in legacy.get("files", {}):
        if name not in transferred and name not in runtime_files:
            Path(name).unlink(missing_ok=True)
    if legacy_path.exists():
        legacy_path.unlink()
    for name in runtime_files:
        Path(name).unlink(missing_ok=True)
    if runtime_path.exists():
        runtime_path.unlink()
    return {"uninstalled": True, "profiles": sorted(profile_names)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cognate")
    subs = parser.add_subparsers(dest="command", required=True)
    for name in ("install", "uninstall-global"):
        subs.add_parser(name)
    for name in ("init", "retry", "uninstall"):
        sub = subs.add_parser(name)
        sub.add_argument("repo", nargs="?", default=".")
        if name == "init":
            sub.add_argument("--decisions", action="store_true",
                             help="enable local decision capture and skip Playwright provisioning")
            sub.add_argument("--agents", choices=("local", "global", "none"))
            sub.add_argument("--hermes-profile")
            interview = sub.add_mutually_exclusive_group()
            interview.add_argument("--interviews", dest="interviews", action="store_true")
            interview.add_argument("--no-interviews", dest="interviews", action="store_false")
            sub.set_defaults(interviews=None)
            prov = sub.add_mutually_exclusive_group()
            prov.add_argument("--provenance", dest="provenance", action="store_true")
            prov.add_argument("--no-provenance", dest="provenance", action="store_false")
            sub.set_defaults(provenance=None)
            sub.add_argument("--non-interactive", action="store_true")
    sub = subs.add_parser("decisions", help="inspect or pause local decision capture")
    actions = sub.add_subparsers(dest="action", required=True)
    for action in ("list", "record", "pause", "resume"):
        cmd = actions.add_parser(action)
        cmd.add_argument("--repo", default=".")
        if action == "list":
            cmd.add_argument("--session")
            cmd.add_argument("--commit", help="show only exact matches frozen at this commit")
            cmd.add_argument("--markdown", action="store_true")
    sub = subs.add_parser("review-trigger")
    sub.add_argument("ref")
    sub.add_argument("--repo", default=".")
    sub = subs.add_parser("watch-interview", help=argparse.SUPPRESS)
    sub.add_argument("sha")
    sub.add_argument("--repo", default=".")
    subs.add_parser("session-id", help=argparse.SUPPRESS)
    sub = subs.add_parser("doctor")
    sub.add_argument("--repo")
    sub = subs.add_parser("intent-dump")
    sub.add_argument("--repo", default=".")
    sub.add_argument("--source", default="opencode")
    sub.add_argument("--summary", default="")
    sub.add_argument("--file", required=True)
    sub = subs.add_parser("configure")
    config_sub = sub.add_subparsers(dest="configure_command", required=True)
    hermes_sub = config_sub.add_parser("hermes")
    hermes_sub.add_argument("--repo", default=".")
    hermes_sub.add_argument("--profile")
    hermes_sub.add_argument("--disable", action="store_true")
    sub = subs.add_parser("contribution")
    contribution_sub = sub.add_subparsers(dest="contribution_command", required=True)
    add = contribution_sub.add_parser("add")
    add.add_argument("--repo", default=".")
    add.add_argument("--architecture-owner", required=True, choices=("human", "shared", "ai"))
    add.add_argument("--role", default="implementer", choices=("implementer",))
    add.add_argument("--decision")
    add.add_argument("--intent", required=True)
    add.add_argument("--files", required=True, help="comma-separated repository paths")
    add.add_argument("--id", help="existing pending ID to refresh after further edits")
    sub = subs.add_parser("architecture")
    architecture_sub = sub.add_subparsers(dest="architecture_command", required=True)
    put = architecture_sub.add_parser("put")
    put.add_argument("--repo", default=".")
    put.add_argument("--id", required=True)
    put.add_argument("--file", required=True)
    sub = subs.add_parser("session", help="read-only OpenCode child session discovery")
    session_sub = sub.add_subparsers(dest="session_command", required=True)
    children = session_sub.add_parser("children")
    children.add_argument("--parent", required=True, help="verified current parent session ID")
    children.add_argument("--repo", default=".", help="exact OpenCode project directory")
    children.add_argument("--db", help="explicit OpenCode database path, if not the default")
    children.add_argument("--server", help="known active local OpenCode v1 server URL (optional)")
    sub = subs.add_parser("playwright", help="run the official Playwright CLI with isolated process handles")
    sub.add_argument("--timeout", type=int, default=playwright_runner.DEFAULT_TIMEOUT,
                     help="command timeout in seconds (default: %(default)s)")
    sub.add_argument("playwright_args", nargs=argparse.REMAINDER, help="-- followed by Playwright CLI arguments")
    args = parser.parse_args(argv)
    if args.command == "playwright":
        # Browser snapshots and page text may contain arbitrary Unicode even
        # when the Windows agent shell uses a legacy code page.
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        try:
            forwarded = args.playwright_args
            if forwarded and forwarded[0] == "--":
                forwarded = forwarded[1:]
            return playwright_runner.invoke(forwarded, cwd=Path.cwd(), timeout=args.timeout)
        except (OSError, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
    dispatch = {"session": session_recovery.children_command, "install": install_global, "init": init_repo, "review-trigger": review_trigger,
                "watch-interview": watch_interview,
                "session-id": session_id, "decisions": decision_command,
                "retry": retry_repo, "doctor": doctor, "intent-dump": intent_dump,
                "uninstall": uninstall_repo,
                "uninstall-global": uninstall_global, "configure": configure_hermes,
                "contribution": contribution_add, "architecture": architecture_put}
    try:
        result = dispatch[args.command](args)
        if isinstance(result, str):
            sys.stdout.buffer.write(result.encode("utf-8"))
        else:
            print(json.dumps(result, sort_keys=True))
        if args.command == "doctor" and not result["ok"]:
            return 1
        return 0
    except (CognateError, OSError, KeyError, ValueError, sqlite3.Error) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
