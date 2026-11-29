---
name: cognate-stage1-review-state
version: 0.1.0
description: "Use when a commit webhook fires; resume per review bookmark."
---

# Cognate Review State (accumulate mode)

One machine-local file per repo: `<gitdir>/cognate/review-state.json` (find `<gitdir>` with `git -C <repo> rev-parse --absolute-git-dir`; this is the review bookmark):

Hermes exposes the current session ID as `${HERMES_SESSION_ID}` when this skill
is viewed. If that token remains unresolved, run `python <repo>/.cognate/cognate.py
session-id` as one terminal call, quoting the absolute path if it has spaces. It prints the inherited ID without inline
code. Verify the value is nonempty before using it; never guess an ID from a
timestamp or nearby session.

```json
{"reviewed_through": "<short sha>", "session_id": "<open interview session or null>", "skipped": [{"from": "<sha>", "to": "<sha>", "note": "..."}]}
```

Missing file = clean slate: treat history up to the triggering commit as unreviewed, but interview only that commit unless the range is small.

## Wake policy (on any commit-review trigger)

1. Read `<gitdir>/cognate/review-state.json` (missing file → clean slate).
2. Compute the range: `git -C <repo> log --oneline <reviewed_through>..<triggering SHA>` (clean slate → just the triggering commit). Use the event SHA as the range end, even if HEAD has moved.
3. **Open session exists (`session_id` non-null):** this webhook starts a separate Hermes session, so do not launch a nested `hermes --resume`. Check the bookmarked session's transcript if available. Only a real user reply in that session counts as engagement; records imported in a commit do not. If the user engaged recently (same day), do NOT re-interview — acknowledge briefly: "commit <sha> landed; unreviewed range is now <n> commits (<first>..<last>)." Update `session_id` only if it changed. Exit the interview flow without questions. If there was no user reply, continue to step 4.
4. **No recent user reply:** start a fresh interview over the unreviewed range ending at the triggering SHA (`git diff <reviewed_through>..<triggering SHA>`, plus per-commit messages: `git log <range>`). Continue prior conversations by reading intent-store records, any available long-term-memory intent nodes, and pending dumps. Before ending the turn with questions, atomically save this session's real ID as `session_id`. Use the expanded ID above, or run `python <repo>/.cognate/cognate.py session-id` as one terminal call. Leave `reviewed_through` unchanged. If the ID is unavailable, leave it null and do not invent one.
5. **Broken anchor:** if `reviewed_through` is not an ancestor of the triggering SHA (history rewritten or a different branch), say so, fall back to the newest relevant intent-store record's sha as the effective anchor when possible, and note the fallback in the interview intro.

## Completion and dismissal

After the interview finishes (or the user dismisses it):

- Interview completed: `reviewed_through` = last sha covered (the range end the user agreed to review), `session_id` = this session's id (keep it open for follow-ups; null it if the user closed the topic).
- User dismisses ("skip", "not now", "this was a mistake-fix, don't bother"): append `{from, to, note}` to `skipped`, set `reviewed_through` to range end, `session_id` = null. Skipped ranges are recorded, never silently dropped.
- Write `<gitdir>/cognate/review-state.json` atomically with the new JSON.

## Coverage question

"What was never interviewed?" = `git log` over recorded `skipped` ranges. Answer from the file, not memory.

## Invariants

- The hook fires on every commit and is never modified by this flow.
- The user never types flags; `wip:`-style conventions are rejected by design.
- Review completion or explicit dismissal is the only thing that advances `reviewed_through`. Saving an open session ID never advances coverage.
- Never leave the state file unparseable; on any doubt, rewrite it from known values and say so.
