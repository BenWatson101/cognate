"""Small Git-local pending contribution store and exact-commit reconciliation."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import subprocess
import uuid


def git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True)
    if check and result.returncode:
        raise ValueError(result.stderr.decode(errors="replace").strip())
    return result


def atomic_json(path: Path, value: dict) -> None:
    import os
    import tempfile
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                     prefix=".cognate-", delete=False) as output:
        json.dump(value, output, indent=2, sort_keys=True)
        output.write("\n")
        temp = Path(output.name)
    os.replace(temp, path)


def safe_files(root: Path, values: list[str]) -> list[str]:
    result = []
    for name in values:
        path = Path(name)
        if path.is_absolute() or ".." in path.parts or not name.strip():
            raise ValueError(f"file must be relative to the repository: {name}")
        target = (root / path).resolve()
        if not target.is_relative_to(root):
            raise ValueError(f"file escapes repository: {name}")
        result.append(path.as_posix())
    return sorted(set(result))


def file_blob_oid(root: Path, name: str) -> str | None:
    if not (root / name).is_file():
        return None
    return git(root, "hash-object", f"--path={name}", "--", name).stdout.decode().strip()


def add_contribution(root: Path, gitdir: Path, *, owner: str, role: str,
                     parent_role: str | None, decision: str | None,
                     intent: str, files: list[str], record_id: str | None = None) -> dict:
    if owner not in ("human", "shared", "ai"):
        raise ValueError("architecture owner must be human, shared, or ai")
    if role not in ("implementer", "implementer-worker"):
        raise ValueError("role must be implementer or implementer-worker")
    if role == "implementer-worker" and parent_role not in ("architecture-partner", "vibe-coder"):
        raise ValueError("implementer-worker requires a parent role")
    if role == "implementer" and parent_role:
        raise ValueError("direct implementer cannot have a parent role")
    if parent_role == "architecture-partner" and owner != "human":
        raise ValueError("Architecture Partner work must be human-owned")
    if parent_role == "vibe-coder" and (owner != "ai" or not decision):
        raise ValueError("Vibe Coder work needs AI ownership and an architecture decision")
    if not intent.strip():
        raise ValueError("contribution intent is required")
    paths = safe_files(root, files)
    if not paths:
        raise ValueError("at least one touched file is required")
    base = git(root, "rev-parse", "--verify", "HEAD", check=False)
    base_sha = base.stdout.decode().strip() if base.returncode == 0 else None
    patch = git(root, "diff", "--binary", "HEAD", "--", *paths, check=False) if base_sha else None
    updating = record_id is not None
    if updating and not re.fullmatch(r"[0-9a-f]{32}", record_id):
        raise ValueError("invalid pending contribution ID")
    record_id = record_id or uuid.uuid4().hex
    record = {"id": record_id, "implementation_author": "ai",
              "architecture_owner": owner, "role": role, "parent_role": parent_role,
              "architecture_decision": decision, "base_sha": base_sha,
              "intent": intent.strip(), "files": paths,
              "file_blob_oid": {name: file_blob_oid(root, name) for name in paths},
              "patch_sha256": hashlib.sha256(patch.stdout).hexdigest() if patch and patch.stdout else None,
              "status": "pending"}
    path = gitdir / "cognate/pending-contributions" / f"{record_id}.json"
    if path.exists():
        previous = json.loads(path.read_text(encoding="utf-8"))
        if previous.get("role") != role or previous.get("architecture_owner") != owner:
            raise ValueError("cannot change role or architecture owner of an existing contribution")
    elif updating:
        raise ValueError("pending contribution does not exist")
    atomic_json(path, record)
    return {"pending": record_id, "path": str(path), "base_sha": base_sha, "files": paths}


def changed_files(root: Path, sha: str) -> list[str]:
    result = git(root, "diff-tree", "--root", "--no-commit-id", "--no-renames",
                 "--name-only", "-z", "-r", sha)
    return sorted(set(result.stdout.decode(errors="surrogateescape").split("\0")) - {""})


def committed_blob_oid(root: Path, sha: str, name: str) -> str | None:
    result = git(root, "rev-parse", "--verify", f"{sha}:{name}", check=False)
    return result.stdout.decode().strip() if result.returncode == 0 else None


def reconcile(root: Path, gitdir: Path, sha: str) -> dict:
    pending_dir = gitdir / "cognate/pending-contributions"
    destination = root / ".cognate/provenance/commits" / f"{sha}.json"
    if destination.exists() or not pending_dir.exists():
        return {"matched": [], "pending": len(list(pending_dir.glob("*.json"))) if pending_dir.exists() else 0}
    parent = git(root, "rev-parse", "--verify", f"{sha}^", check=False)
    parent_sha = parent.stdout.decode().strip() if parent.returncode == 0 else None
    changed = set(changed_files(root, sha))
    candidates = []
    for path in sorted(pending_dir.glob("*.json")):
        entry = json.loads(path.read_text(encoding="utf-8"))
        files = set(entry.get("files", []))
        if not files or not files <= changed or entry.get("base_sha") != parent_sha:
            continue
        if all(committed_blob_oid(root, sha, name) == entry.get("file_blob_oid", {}).get(name)
               for name in files):
            candidates.append((path, entry))
    selected = []
    covered = set()
    for path, entry in candidates:
        files = set(entry["files"])
        if files & covered:
            return {"matched": [], "pending": len(list(pending_dir.glob("*.json"))),
                    "reason": "overlapping contribution claims"}
        covered |= files
        selected.append((path, entry))
    architecture_paths = {
        f".cognate/architecture/records/{entry['architecture_decision']}.md"
        for _, entry in selected if entry.get("architecture_decision")
    }
    if covered | (architecture_paths & changed) != changed:
        return {"matched": [], "pending": len(list(pending_dir.glob("*.json"))),
                "reason": "pending contributions do not cover the exact committed diff"}
    if not selected:
        return {"matched": [], "pending": len(list(pending_dir.glob("*.json")))}
    record = {"commit": sha, "implementation_author": "ai", "contributions":
              [{**entry, "status": "consumed", "commit": sha} for _, entry in selected]}
    atomic_json(destination, record)
    for path, _ in selected:
        path.unlink()
    return {"matched": [entry["id"] for _, entry in selected],
            "pending": len(list(pending_dir.glob("*.json"))), "path": str(destination)}


def architecture_put(root: Path, record_id: str, body: str) -> dict:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", record_id):
        raise ValueError("architecture id must be lowercase letters, digits, and hyphens")
    if not body.strip():
        raise ValueError("architecture record is empty")
    required = ("OUTCOME", "BOUNDARY", "MODEL", "OWNERSHIP", "INVARIANTS",
                "ASSUMPTIONS", "TRADEOFFS", "DEFERRED", "VERIFICATION")
    missing = [section for section in required if not re.search(rf"(?im)^\s*{section}\b", body)]
    if missing:
        raise ValueError("architecture record missing sections: " + ", ".join(missing))
    path = root / ".cognate/architecture/records" / f"{record_id}.md"
    if path.exists():
        raise ValueError(f"architecture record exists: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("---\narchitecture_owner: ai\nid: " + record_id + "\n---\n\n" + body.rstrip() + "\n", encoding="utf-8")
    return {"recorded": record_id, "path": str(path)}
