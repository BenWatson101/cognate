"""Session-scoped decision histories. Only explicit code snapshots cross into Git review."""
from __future__ import annotations

from contextlib import closing, contextmanager
import json
from pathlib import Path
import re
import sqlite3

from .agents import ROLE_NAMES
from .provenance import changed_files, committed_blob_oid, file_blob_oid, git, safe_files
from .session_recovery import require_id


@contextmanager
def store(gitdir: Path):
    # Writers (including a simultaneous post-commit hook) must see a whole transition.
    with closing(sqlite3.connect(gitdir / "cognate/decisions.db", timeout=3)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS topics (
            session TEXT, topic TEXT, state TEXT, PRIMARY KEY(session, topic))""")
        db.execute("""CREATE TABLE IF NOT EXISTS matches (
            sha TEXT, session TEXT, topic TEXT, state TEXT, PRIMARY KEY(sha, session, topic))""")
        db.execute("""CREATE TABLE IF NOT EXISTS signals (
            session TEXT, message TEXT, position INTEGER, topic TEXT, kind TEXT,
            PRIMARY KEY(session, message, position))""")
        db.execute("BEGIN IMMEDIATE")
        yield db


def label(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", value):
        raise ValueError("use a short lowercase topic slug")
    return value


def short(value: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 400 or not value.isprintable():
        raise ValueError("use a one-line summary of at most 400 characters")
    if re.search(r"(?i)private key|bearer\s+\S+|(?:password|token|api[_-]?key)\s*[:=]|"
                 r"\b(?:sk-|gh[pousr]_|github_pat_|AKIA)[\w-]{12,}", value):
        raise ValueError("remove credentials from the summary")
    return value.strip()


# An agent identifies the topic and meaning. Check authority claims against an
# actual user sentence. False negatives are preferable to manufacturing consent.
SIGNALS = {
    "choose": r"(?:let's|let us|i (?:want|need|choose|decided)|we (?:need|will)|use|keep|make|put)\b",
    "delegate": r"(?:you (?:can (?:choose|decide|pick)|decide|choose|pick)|use your (?:best )?judg[e]?ment|"
                r"(?:figure|work) .+ (?:yourself|on your own)|i(?:'ll| will) leave .+ to you|up to you)\b",
    "approve": r"(?:let's (?:do that|go with|use)|go with|i approve|implement (?:that|this) (?:design|approach)|"
               r"adopt (?:that|this))\b",
    "reject": r"(?:no\b|reject\b|don't\b|do not\b|i don't want\b|drop\b|scrap\b)",
    "understand": r"(?:i (?:understand|get it|see how)|that makes sense)\b",
}


def evidence(kind: str, sentence: str) -> None:
    if not isinstance(sentence, str) or not sentence.strip():
        raise ValueError("missing current user evidence")
    if kind not in SIGNALS:
        return
    text = sentence.lower().replace("’", "'").strip()
    text = re.sub(r"^(?:(?:yeah|yes|ok(?:ay)?|please|actually|alright)[, !.]+)+", "", text)
    if (not re.match(SIGNALS[kind], text) or "?" in text or
            (kind == "choose" and (re.match(SIGNALS["delegate"], text) or
                                   re.match(r"let's (?:do that|go with|discuss|explore|try|consider|implement|"
                                            r"get (?:this|that|it)\b)", text))) or
            re.search(r"\b(?:maybe|might|if|unless|but|perhaps|could|instead of)\b", text) or
            (kind != "reject" and re.search(
                r"\b(?:no|not|nothing|none|never|don't|cannot|can't|won't|commit|push|ship)\b", text))):
        raise ValueError("ambiguous user signal; leave this open or record a proposal")


def transition(state: dict, note: dict, message: str, sentence: str) -> None:
    kind = note["kind"]
    if kind not in (*SIGNALS, "explore", "constraint", "propose", "select"):
        raise ValueError("unknown decision event")
    actor = "ai" if kind in ("propose", "select") else "human"
    if actor == "human":
        evidence(kind, sentence)
    events = state["history"]
    entry = {"message": message, "kind": kind, "actor": actor,
             "recorded_by": note["agent"], "summary": short(note["summary"])}
    if note.get("reason"):
        entry["reason"] = short(note["reason"])
    if any(old["message"] == message and old["kind"] == kind and old["summary"] == entry["summary"]
           for old in events):
        return
    number = len(events) + 1
    entry["number"] = number
    current = state.get("current")
    proposals = state["proposals"]
    if len(proposals) > 1 and kind in ("approve", "reject", "understand"):
        raise ValueError("multiple alternatives are open; do not guess which one the user meant")
    proposal = proposals[-1] if proposals else None
    target = proposal or current
    if kind in ("approve", "understand", "reject") and target and events[target - 1]["message"] == message:
        raise ValueError("a user reaction must come after the idea it refers to")
    if kind == "propose":
        # Discussing an alternative does not erase an existing choice.
        proposals.append(number)
        if not current and not state["delegation"]:
            state["status"] = "proposed"
    elif kind == "understand":
        if not target:
            raise ValueError("no choice or proposal to acknowledge")
        entry["target"] = target
        state["understood"] = target
    elif kind == "reject" and proposal:
        entry["target"] = proposals.pop()
        state["delegation"] = None
        if not current:
            state["status"] = "rejected"
    elif kind == "delegate":
        state["delegation"] = number
        if not current:
            state["status"] = "delegated-open"
    elif kind in ("approve", "reject", "choose", "select"):
        if kind == "approve":
            if not target or (not proposal and state["status"] not in ("assumed", "delegated")):
                raise ValueError("approval requires an active AI proposal or choice")
            entry["target"] = target
        if kind == "select" and current and state["status"] in ("human-choice", "approved") and not state["delegation"]:
            raise ValueError("cannot replace an accepted choice without delegation")
        if kind == "reject" and not current and not state["delegation"]:
            raise ValueError("nothing to reject")
        if kind != "approve" or proposal:
            state.pop("snapshot", None)
            state.pop("approved_by", None)
            if target and kind != "approve":
                entry["supersedes"] = target
            if current and current != target:
                entry["previous_choice"] = current
        proposals.clear()
        delegation = state["delegation"]
        state["delegation"] = None
        if kind == "approve":
            state.update(current=target, status="approved", approved_by=number)
        elif kind == "reject":
            state.update(current=None, status="rejected")
        elif kind == "choose":
            state.update(current=number, status="human-choice")
        elif kind == "select":
            state.update(current=number, status="delegated" if delegation else "assumed")
            if delegation:
                entry["delegated_by"] = delegation
    active = state["current"] or (proposals[0] if len(proposals) == 1 else None)
    state["understanding"] = "acknowledged" if active and active == state.get("understood") else "unknown"
    events.append(entry)


def snapshot(root: Path, files: list[str]) -> dict:
    if not isinstance(files, list) or not 1 <= len(files) <= 100 or not all(isinstance(f, str) for f in files):
        raise ValueError("supply 1-100 repository file paths")
    base = git(root, "rev-parse", "--verify", "HEAD", check=False).stdout.decode().strip() or None
    blobs = {}
    for name in safe_files(root, files):
        path = root / name
        if (path.resolve() != path or any(part.lower() == ".git" for part in path.parts) or path.is_dir()
                or not name.isprintable() or name == "."):
            raise ValueError("expected a regular file or deletion inside the repository")
        old = committed_blob_oid(root, base, name) if base else None
        new = file_blob_oid(root, name)
        if old == new:
            raise ValueError(f"no content change for {name}")
        blobs[name] = new
    return {"base": base, "blobs": blobs}


def record(root: Path, gitdir: Path, data: dict) -> dict:
    """The OpenCode adapter supplies agent, session, message and ephemeral evidence."""
    session, topic = require_id(data["session"]), label(data["topic"])
    agent, message = data["agent"], data["message"]
    if agent not in ROLE_NAMES or not isinstance(message, str) or not re.fullmatch(
            r"msg_[A-Za-z0-9_-]{1,200}", message):
        raise ValueError("invalid agent or message")
    with store(gitdir) as db:
        row = db.execute("SELECT state FROM topics WHERE session=? AND topic=?", (session, topic)).fetchone()
        state = json.loads(row[0]) if row else {
            "session": session, "topic": topic, "status": "open", "history": [],
            "current": None, "proposals": [], "delegation": None, "understanding": "unknown"}
        if data["kind"] == "attach":
            if agent != "implementer" or state["status"] not in ("assumed", "delegated", "approved", "human-choice"):
                raise ValueError("only Implementer can attach a choice; proposals are still open")
            state["snapshot"] = snapshot(root, data["files"])
        else:
            transition(state, data, message, data.get("sentence", ""))
            # A generic "go with that" must not silently accept several topics.
            # Store the sentence position only, never the user's original text.
            if data["kind"] in ("choose", "approve", "delegate", "reject"):
                position = data.get("position", 1)
                if type(position) is not int or position < 1:
                    raise ValueError("invalid user sentence position")
                key = (session, message, position)
                prior = db.execute("SELECT topic,kind FROM signals WHERE session=? AND message=? AND position=?",
                                   key).fetchone()
                if prior and prior != (topic, data["kind"]):
                    raise ValueError("that sentence already applies to another decision")
                db.execute("INSERT OR IGNORE INTO signals VALUES (?,?,?,?,?)", (*key, topic, data["kind"]))
        db.execute("INSERT OR REPLACE INTO topics VALUES (?,?,?)", (session, topic, json.dumps(state)))
        return state


def reconcile(root: Path, gitdir: Path, sha: str) -> dict:
    """Freeze only the named files, never infer consent or semantic correctness."""
    if not (gitdir / "cognate/decisions.db").is_file():
        return {"matched": []}
    parents = git(root, "show", "-s", "--format=%P", sha).stdout.decode().split()
    if len(parents) > 1:
        return {"matched": [], "skipped": "merge"}
    base = parents[0] if parents else None
    changed = set(changed_files(root, sha))
    matched = []
    with store(gitdir) as db:
        for session, topic, raw in db.execute("SELECT session,topic,state FROM topics").fetchall():
            state = json.loads(raw)
            claim = state.get("snapshot")
            if not claim or claim["base"] != base or not claim["blobs"].keys() <= changed:
                continue
            if any(committed_blob_oid(root, sha, path) != oid for path, oid in claim["blobs"].items()):
                continue
            db.execute("INSERT OR IGNORE INTO matches VALUES (?,?,?,?)", (sha, session, topic, raw))
            del state["snapshot"]
            state["last_match"] = {"commit": sha, "choice": state["current"]}
            db.execute("UPDATE topics SET state=? WHERE session=? AND topic=?",
                       (json.dumps(state), session, topic))
            matched.append(topic)
    return {"matched": matched}


def read(gitdir: Path, session: str | None = None, sha: str | None = None) -> list[dict]:
    if session:
        require_id(session)
    if not (gitdir / "cognate/decisions.db").is_file():
        return []
    with store(gitdir) as db:
        query, params = ("SELECT state FROM matches WHERE sha=?", [sha]) if sha else (
            "SELECT state FROM topics WHERE 1", [])
        if session:
            query += " AND session=?"
            params.append(session)
        return [json.loads(row[0]) for row in db.execute(query + " ORDER BY session,topic", params)]


def markdown(items: list[dict], sha: str | None) -> str:
    lines = ["# Decision history", "", "Agent interpretations. A code match only verifies file contents."]
    if sha:
        lines.extend(["", f"Commit `{sha}`"])
    for item in items:
        lines.extend(["", f"## {item['topic']} ({item['status']})", "",
                      f"Session `{item['session']}` · Understanding {item['understanding']}", ""])
        for event in item["history"]:
            refs = [f"{key.replace('_', ' ')} #{event[key]}" for key in
                    ("target", "supersedes", "previous_choice", "delegated_by") if key in event]
            reason = f" — {event['reason']}" if "reason" in event else ""
            reference = f" ({', '.join(refs)})" if refs else ""
            lines.append(f"{event['number']}. **{event['actor']} / {event['kind']}**{reference} "
                         f"{event['summary']}{reason} ({event['recorded_by']}, `{event['message']}`)")
        if "snapshot" in item:
            files = ", ".join(f"`{path}`" for path in item["snapshot"]["blobs"])
            lines.extend(["", ("Matched" if sha else "Pending") + " files " + files])
        if not sha and "last_match" in item:
            match = item["last_match"]
            lines.extend(["", f"Last code match for #{match['choice']} in `{match['commit']}`"])
    return "\n".join(lines) + "\n"
