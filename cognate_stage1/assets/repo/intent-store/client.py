#!/usr/bin/env python3
"""intent-store: SHA-anchored design-intent records as markdown, JSON CLI surface."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any, Optional

RECORDS_DIR = Path(__file__).resolve().parent / "records"


def print_json(value: Any, compact: bool = False) -> None:
    print(json.dumps(value, indent=None if compact else 2, sort_keys=True, default=str))


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    fields: dict[str, str] = {}
    body = text
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            for line in text[3:end].strip().splitlines():
                if ":" in line:
                    key, _, val = line.partition(":")
                    fields[key.strip()] = val.strip()
            body = text[end + 4:].lstrip("\n")
    return fields, body


def read_record(path: Path) -> dict[str, Any]:
    fields, body = parse_frontmatter(path.read_text(encoding="utf-8"))
    return {
        "id": path.stem,
        "sha": fields.get("sha", ""),
        "slug": fields.get("slug", ""),
        "branch": fields.get("branch", ""),
        "date": fields.get("date", ""),
        "files": [f.strip() for f in fields.get("files", "").split(",") if f.strip()],
        "path": str(path),
        "body": body,
    }


def cmd_put(args: argparse.Namespace) -> dict[str, Any]:
    slug = args.slug.strip().lower().replace(" ", "-")
    if not args.sha or not slug:
        raise ValueError("--sha and --slug are required")
    rec_id = f"{args.sha}-{slug}"
    path = RECORDS_DIR / f"{rec_id}.md"
    if path.exists() and not args.force:
        raise ValueError(f"record exists: {rec_id} (use --force to replace)")
    body = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
    if not body.strip():
        raise ValueError("empty body")
    RECORDS_DIR.mkdir(parents=True, exist_ok=True)
    fm = [f"sha: {args.sha}", f"slug: {slug}", f"branch: {args.branch or ''}",
          f"date: {date.today().isoformat()}"]
    if args.files:
        fm.append("files: " + ",".join(f.strip() for f in args.files.split(",") if f.strip()))
    path.write_text("---\n" + "\n".join(fm) + "\n---\n\n" + body, encoding="utf-8")
    return {"stored": rec_id, "path": str(path)}


def cmd_get(args: argparse.Namespace) -> dict[str, Any]:
    path = RECORDS_DIR / f"{args.id}.md"
    if not path.exists():
        raise ValueError(f"no record: {args.id}")
    return read_record(path)


def cmd_list(args: argparse.Namespace) -> dict[str, Any]:
    records = [read_record(p) for p in RECORDS_DIR.glob("*.md")] if RECORDS_DIR.exists() else []
    records.sort(key=lambda r: (r["date"], r["id"]), reverse=True)
    if args.sha:
        records = [r for r in records if r["sha"] == args.sha]
    if args.branch:
        records = [r for r in records if r["branch"] == args.branch]
    records = records[: args.limit]
    for r in records:
        r.pop("body")
    return {"count": len(records), "records": records}


def cmd_find(args: argparse.Namespace) -> dict[str, Any]:
    needle = args.query.lower()
    hits = []
    for p in (RECORDS_DIR.glob("*.md") if RECORDS_DIR.exists() else []):
        rec = read_record(p)
        haystack = " ".join([rec["id"], rec["slug"], rec["sha"], rec["body"],
                             " ".join(rec["files"])]).lower()
        if needle in haystack:
            rec.pop("body")
            hits.append(rec)
    hits.sort(key=lambda r: (r["date"], r["id"]), reverse=True)
    return {"count": len(hits[: args.limit]), "records": hits[: args.limit]}


def cmd_delete(args: argparse.Namespace) -> dict[str, Any]:
    path = RECORDS_DIR / f"{args.id}.md"
    if not path.exists():
        raise ValueError(f"no record: {args.id}")
    path.unlink()
    return {"deleted": args.id}


def main(argv: Optional[list[str]] = None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--compact", action="store_true", help="emit compact JSON")

    parser = argparse.ArgumentParser(description="Design-intent record store (markdown files, JSON CLI).")
    subparsers = parser.add_subparsers(dest="command", required=True)

    p = subparsers.add_parser("put", help="store a record", parents=[common])
    p.add_argument("--sha", required=True)
    p.add_argument("--slug", required=True)
    p.add_argument("--branch", default="")
    p.add_argument("--files", default="", help="comma-separated touched paths")
    p.add_argument("--file", required=True, help="body source: '-' for stdin, or a path")
    p.add_argument("--force", action="store_true", help="replace an existing record")
    p.set_defaults(func=cmd_put)

    p = subparsers.add_parser("get", help="fetch one record by id", parents=[common])
    p.add_argument("id")
    p.set_defaults(func=cmd_get)

    p = subparsers.add_parser("list", help="list records, newest first", parents=[common])
    p.add_argument("--sha")
    p.add_argument("--branch")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_list)

    p = subparsers.add_parser("find", help="substring search over slug, sha, body, files", parents=[common])
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_find)

    p = subparsers.add_parser("delete", help="delete a record by id", parents=[common])
    p.add_argument("id")
    p.set_defaults(func=cmd_delete)

    args = parser.parse_args(argv)
    try:
        result = args.func(args)
        print_json(result, compact=args.compact)
        return 0
    except (OSError, ValueError, RuntimeError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
