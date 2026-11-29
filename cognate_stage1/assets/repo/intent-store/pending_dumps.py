#!/usr/bin/env python3
"""pending-dumps: JSON-file store of intent dumps awaiting the next commit interview.

Used by the intent-dump webhook agent (write) and the cognate-interview skill (read).
One machine-local file per repo: <gitdir>/cognate/pending-dumps.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import uuid
from pathlib import Path
import subprocess
from typing import Any, Optional

def store_path(repo: str) -> Path:
    result = subprocess.run(["git", "rev-parse", "--absolute-git-dir"], cwd=repo,
                            text=True, capture_output=True)
    if result.returncode:
        raise ValueError(f"not a Git repository: {repo}")
    return Path(result.stdout.strip()) / "cognate/pending-dumps.json"


def load(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError(f"pending dump store is not a list: {path}")
        return data
    except (json.JSONDecodeError, OSError) as exc:
        raise ValueError(f"cannot read pending dump store {path}: {exc}") from exc


def save(path: Path, dumps: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=".pending-", delete=False) as tmp:
        json.dump(dumps, tmp, indent=2)
        tmp.write("\n")
        temp = Path(tmp.name)
    os.replace(temp, path)


def cmd_add(args: argparse.Namespace) -> dict[str, Any]:
    path = store_path(args.repo)
    dumps = load(path)
    content = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
    if not content.strip():
        raise ValueError("empty intent dump")
    entry = {
        "id": f"{int(time.time())}-{uuid.uuid4().hex[:12]}",
        "repo": args.repo,
        "branch": args.branch,
        "source": args.source,
        "summary": args.summary or "",
        "content": content,
        "added_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    dumps.append(entry)
    save(path, dumps)
    return {"added": entry["id"], "store": str(path), "pending": len(dumps)}


def cmd_list(args: argparse.Namespace) -> dict[str, Any]:
    dumps = load(store_path(args.repo))
    return {"count": len(dumps), "dumps": dumps[: args.limit]}


def cmd_clear(args: argparse.Namespace) -> dict[str, Any]:
    path = store_path(args.repo)
    dumps = load(path)
    if args.id:
        remaining = [d for d in dumps if d.get("id") != args.id]
        removed = len(dumps) - len(remaining)
    else:
        remaining, removed = [], len(dumps)
    save(path, remaining)
    return {"removed": removed, "remaining": len(remaining)}


def main(argv: Optional[list[str]] = None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo", required=True, help="repo path the dump belongs to")
    common.add_argument("--compact", action="store_true")

    parser = argparse.ArgumentParser(description="Pending intent-dump store (JSON files).")
    subparsers = parser.add_subparsers(dest="command", required=True)

    p = subparsers.add_parser("add", help="append a dump (body from --file or stdin)", parents=[common])
    p.add_argument("--branch", default="")
    p.add_argument("--source", default="manual")
    p.add_argument("--summary", default="")
    p.add_argument("--file", required=True, help="'-' for stdin, or a path")
    p.set_defaults(func=cmd_add)

    p = subparsers.add_parser("list", help="list pending dumps for a repo", parents=[common])
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_list)

    p = subparsers.add_parser("clear", help="remove one dump (--id) or all for a repo", parents=[common])
    p.add_argument("--id")
    p.set_defaults(func=cmd_clear)

    args = parser.parse_args(argv)
    try:
        result = args.func(args)
        print(json.dumps(result, indent=None if args.compact else 2, sort_keys=True))
        return 0
    except (OSError, ValueError, RuntimeError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
