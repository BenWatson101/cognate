---
name: delegation-recovery
description: Preserve OpenCode child session identity during authorized delegation, interruption, resume, replacement or restart. Recover a missing task_id without silently creating another worker.
---

# Agent session lifecycle

OpenCode owns sessions and execution. Cognate preserves identity and guides
recovery; it is not a scheduler. Role permissions, authorization, architecture
ownership and write scope always apply.

## Meaning of requests

- Delegate / start: after existing approval gates, launch a new worker with a
  bounded handoff. Omit task_id only when a new session is intended.
- Interrupt / pause / stop for now: stop the identified worker using OpenCode's
  native cancellation/abort controls (or ask the user to do so when unavailable).
  Preserve session history and partial files. No automatic restart.
- Resume / continue their work / pick up where they left off: resume the
  original session via Task with its verified task_id. Keep history and files.
- Replace: explicitly authorized new worker, retaining existing files and
  handing over the original scope, evidence and unfinished work.
- Restart: explicitly authorized new worker to reconsider the task from the
  beginning. Never interpret restart as permission to revert/delete files;
  clarify any requested rollback separately.
- Cancel / abandon: stop work and do not resume until newly authorized.
  Cancellation is not session deletion, rollback or external process cleanup.

## Delegation and recovery

1. Use a distinctive short Task description, the approved handoff and the
   correct subagent_type. Record the returned session ID, description, role,
   decision and scope in the parent conversation. Do not invent IDs or write
   unrelated project metadata. If multiple workers are authorized, track each
   separately and do not overlap write scopes.
2. When interrupted, distinguish a cancelled call from a stopped child.
   Inspect native child session/activity state. A tool failure, an absent ID,
   changed files, a DB timestamp or an old message is not proof of idle.
   Do not duplicate active work. Do not poll an ordinary running background
   job contrary to OpenCode's instructions.
3. On an authorized resume, recover the original ID from Task output or
   metadata, the OpenCode child-session UI, or the read-only discovery command
   below. Identify the CURRENT parent from the UI or trusted runtime context.
   If not available, ask the user for it; never choose the latest parent by
   timestamp. Match direct parent, project directory, task title/description,
   role, known IDs and creation/update time. Multiple plausible matches require
   disambiguation; never select the latest by default.
4. Confirm the exact direct child still exists and is idle on the SAME active
   OpenCode server or via the user's live session UI. If the status is unknown,
   ask for confirmation; if busy/retrying, do not resume or replace until
   interruption has been confirmed. A separate server or DB reader cannot
   establish live status. Also consider lingering shell/dev server/browser
   processes from the interruption; don't kill unrelated processes.
5. Resume using OpenCode's Task tool with the original subagent_type and
   task_id. Pass only the continuation instruction, changed constraints and
   known interruption details. Keep the original architecture/provenance
   decision. Validate the returned session ID; if absent or different, stop
   and investigate. OpenCode v1 can silently create a new child when an ID no
   longer resolves, so preflight immediately before resume. The preflight is
   not atomic; it cannot eliminate a race.
6. If resume fails, do not retry blindly or substitute a fresh worker.
   Explain the exact blocker. Ask for explicit replacement/restart approval
   if the original is genuinely unrecoverable. Before replacement, confirm
   the old worker is stopped (including conflicting external work) and hand
   off partial files, known errors, scope and pending verification. Never
   duplicate provenance or claim that a new worker is the original.

## Read-only discovery

From the initialized repository's exact OpenCode working directory:

```sh
python .cognate/cognate.py session children --parent ses_PARENT
```

Use the exact parent ID, not the example. This reads the default OpenCode v1
SQLite database in read-only mode. For a nondefault DB, supply a verified
`--db` path. It returns only direct child metadata scoped to the parent,
project and directory; live state is unknown. It does not read messages,
create a database, write records or control agents.

Prefer native live UI/API for activity. If you know the URL of the SAME
running OpenCode v1 server (not a newly started server), use:

```sh
python .cognate/cognate.py session children --parent ses_PARENT --server http://127.0.0.1:PORT
```

Use the actual verified port. This queries v1 session/children/status endpoints
in the repository directory, with a bounded timeout. Use only a verified
local server; do not scan ports, launch a new server, guess credentials or
send IDs outside localhost. Credentials, when configured, come from existing
OPENCODE_SERVER_USERNAME/PASSWORD environment variables, never prompt text.
A missing status entry is reported separately: v1 removes idle entries from
its status map, but absence is not sufficient proof of idle on an unverified
server or workspace. Confirm in the live UI when uncertain. Database fallback
cannot infer live status. If the API/schema is unsupported, report it and use
the native UI rather than modifying or migrating OpenCode storage.

Keep recovery concise. Never bypass the native Task permission gate with
direct API prompts, edit the database, delete sessions, or start an unrelated
worker just to make progress. If the skill/helper is unavailable in an older
project, preserve the same policy manually and report the missing capability.
