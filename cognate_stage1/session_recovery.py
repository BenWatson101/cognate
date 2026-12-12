"""Read-only child discovery for the OpenCode v1 session lifecycle.

Schema and HTTP routes checked against upstream v1.18.35. OpenCode owns all
execution; this module never launches, aborts, resumes or deletes sessions.
"""
from __future__ import annotations

import base64
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, ProxyHandler

SESSION_ID = re.compile(r"ses_[A-Za-z0-9_-]{1,200}")
FIELDS = ("id", "parent_id", "project_id", "directory", "title",
          "time_created", "time_updated")


def require_id(value: str) -> str:
    if not isinstance(value, str) or not SESSION_ID.fullmatch(value):
        raise ValueError("Supply an exact OpenCode session ID (ses_...)")
    return value


def database_path() -> Path:
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "opencode"
    value = os.environ.get("OPENCODE_DB", "opencode.db")
    if value == ":memory:":
        raise ValueError("In-memory OpenCode database; use the live UI or verified server")
    return data / value


def same_directory(value: str, repo: Path) -> bool:
    return isinstance(value, str) and bool(value) and Path(value).is_absolute() and (
        os.path.normcase(str(Path(value).resolve())) == os.path.normcase(str(repo.resolve())))


def discover_db(parent: str, repo: Path, db: Path) -> dict:
    require_id(parent)
    if not db.is_file():
        raise ValueError("OpenCode database not found; use --db with a verified path or native UI")
    try:
        with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only=ON")
            columns = {row[1] for row in conn.execute("PRAGMA table_info(session)")}
            if not set(FIELDS).issubset(columns):
                raise ValueError("Unsupported OpenCode session schema; use native UI or verified server")
            fields = ", ".join(FIELDS + (("agent",) if "agent" in columns else ()) +
                               (("time_archived",) if "time_archived" in columns else ()))
            conn.execute("BEGIN")
            p = conn.execute(f"SELECT {fields} FROM session WHERE id=?", (parent,)).fetchone()
            if not p or not same_directory(p["directory"], repo):
                raise ValueError("Parent session not found in the exact project directory")
            rows = conn.execute(f"SELECT {fields} FROM session WHERE parent_id=? AND project_id=? "
                                "ORDER BY time_created, id", (parent, p["project_id"])).fetchall()
            children = [dict(row, live_status="unknown") for row in rows
                        if same_directory(row["directory"], repo) and row["id"] != parent]
    except sqlite3.Error as exc:
        raise ValueError(f"Cannot read OpenCode session database: {exc}") from exc
    return {"parent_id": parent, "source": "sqlite-read-only", "children": children,
            "live_status_verified": False}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("OpenCode server redirected; use the verified local v1 URL")


def get_json(server: str, route: str, repo: Path):
    parsed = urlsplit(server)
    if (parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost", "::1")
            or parsed.username or parsed.password or parsed.path not in ("", "/")
            or parsed.query or parsed.fragment or parsed.port is None):
        raise ValueError("Supply the known local OpenCode server URL with its port")
    url = server.rstrip("/") + route + "?" + urlencode({"directory": str(repo.resolve())})
    headers = {"Accept": "application/json"}
    password = os.environ.get("OPENCODE_SERVER_PASSWORD")
    if password:
        username = os.environ.get("OPENCODE_SERVER_USERNAME") or "opencode"
        token = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
        headers["Authorization"] = "Basic " + token
    opener = build_opener(ProxyHandler({}), NoRedirect())
    try:
        with opener.open(Request(url, headers=headers), timeout=5) as response:
            payload = response.read(4 * 1024 * 1024 + 1)
        if len(payload) > 4 * 1024 * 1024:
            raise ValueError("OpenCode response too large")
        return json.loads(payload)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot query local OpenCode v1 server: {exc}") from exc


def discover_server(parent: str, repo: Path, server: str) -> dict:
    require_id(parent)
    p = get_json(server, f"/session/{parent}", repo)
    if (not isinstance(p, dict) or p.get("id") != parent
            or not same_directory(p.get("directory"), repo)
            or not isinstance(p.get("projectID"), str)):
        raise ValueError("Parent session not found in the exact project directory")
    rows = get_json(server, f"/session/{parent}/children", repo)
    statuses = get_json(server, "/session/status", repo)
    if not isinstance(rows, list) or not isinstance(statuses, dict):
        raise ValueError("Unsupported OpenCode v1 session response")
    children = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Unsupported OpenCode v1 child response")
        if (row.get("parentID") != parent or row.get("projectID") != p["projectID"]
                or row.get("id") == parent or not same_directory(row.get("directory"), repo)):
            continue
        child = require_id(row.get("id"))
        status = statuses.get(child)
        state = status.get("type") if isinstance(status, dict) else None
        if state not in ("busy", "retry", "idle"):
            state = "not-listed" if child not in statuses else "unknown"
        time = row.get("time")
        if not isinstance(time, dict):
            time = {}
        children.append({"id": child, "parent_id": parent, "project_id": row["projectID"],
                         "directory": row["directory"], "title": row.get("title"),
                         "agent": row.get("agent"), "time_created": time.get("created"),
                         "time_updated": time.get("updated"), "time_archived": time.get("archived"),
                         "live_status": state})
    return {"parent_id": parent, "source": "local-v1-server", "children": children,
            "live_status_verified": False,
            "note": "Caller must verify this is the same active server/workspace; not-listed is not proof of idle."}


def children_command(args) -> dict:
    repo = Path(args.repo).resolve()
    if not repo.is_dir():
        raise ValueError("Project directory does not exist")
    if args.server and args.db:
        raise ValueError("Choose --server or --db, not both")
    if args.server:
        return discover_server(args.parent, repo, args.server)
    return discover_db(args.parent, repo, Path(args.db) if args.db else database_path())
