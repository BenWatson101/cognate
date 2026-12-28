# Decision capture

## What counts as a decision?

Each session has its own topics. One topic should describe one choice, such as
`grid-interval-placement`. The active model identifies relevant signals in
conversation and invokes the project plugin. No user-authored forms, separate
classifier, background transcript scan or additional API key are needed.

| Conversation | Recorded interpretation |
| --- | --- |
| “What if we supported cutouts?” | Exploration. No choice yet. |
| “We could subtract one rectangle.” | AI proposal. |
| “That makes sense.” | Acknowledgement. Approval remains open. |
| “Yeah, let's do that.” | User approves the proposal. The AI remains its author. |
| “Use a polygon instead.” | Human choice. Previous events remain in the history. |
| “Figure out the snapping math yourself.” | One delegated choice on the snapping topic. |
| Builder selects a closed-form solution. | AI choice linked to that delegation. |
| Builder also picks a category deletion fallback. | AI assumption on a different topic, even if tested and committed. |

Classmate can read code and record notes but cannot edit the project or attach
files. Builder can edit, verify and attach. The Builder prompt requests plan approval.
Enforce stricter permissions in OpenCode when needed. Both roles use the same tools and active session history.

- `cognate_note` records a short paraphrase and optional stated reason. The plugin
  supplies the current session, agent and user message ID. For human signals it
  selects an actual sentence from the current user turn. Fenced code, blockquote
  lines, ignored and synthetic parts are skipped. The CLI checks English phrases
  for choice, approval, rejection, acknowledgement and delegation. A generic
  reaction with multiple proposals in one topic is left unresolved. Each user
  sentence can grant authority for at most one topic.
- `cognate_recall` returns topics for that session. Switching roles keeps context.
  A new session starts with independent topics and no inherited authority.
- `cognate_attach` binds the active choice to the current Git parent and the
  working-tree blobs for selected changed files. Builder should call it after
  final edits and tests, before a commit, even if the user plans to commit by hand.

The model can miss a decision, misread its scope, select the wrong sentence,
or omit a tool call. Wording checks can reject genuine signals. The history
records interpretations. It cannot establish consent, authorship or comprehension.
Use a normal follow-up to correct a decision on the same topic. New choices
supersede older ones. Acknowledgement and approval are independent.

## What happens on commit?

The local post-commit hook freezes matching history against the exact SHA. It
requires the same parent, every attached path in the diff, and the same Git blob
for each path. This checks file contents only. Additional unrelated files may
coexist in the commit. Legacy AI contribution claims still use their original
whole-diff checks. A match never upgrades an assumption to approval.

Partial commits, later edits, intervening commits and merges leave a claim
pending. Refresh the attachment before committing the intended version. If the
hook was skipped, `python .cognate/cognate.py review-trigger HEAD` can retry
the match against that SHA. This also triggers any enabled Hermes interview.
Later changes to a topic leave previous commit views intact.

## Local data and limits

The adapter keeps current text in memory until the next turn or session idle.
It sends a selected sentence to the local CLI over stdin. The SQLite store at
`.git/cognate/decisions.db` holds summaries, reasons, session and message IDs,
topic history, file paths and Git identifiers. It has no transcript field and
is never staged by the hook. Summaries can still contain sensitive details.
Review exports before sharing. OpenCode and the selected provider retain their
usual access to chat and tool calls. If interviews are enabled, the webhook
adds a match count and Hermes can read summaries for that SHA locally.

`decisions pause` stops new records and reconciliation. Existing history stays
readable. `decisions resume` does not backfill conversations. Uninstall with
`python .cognate/cognate.py uninstall` to restore the previous hook and remove
the managed plugin and runtime. As with Stage 1, local agent files and data
remain. For a clean removal, separately remove the two agent files and the
local database after checking for customizations or records you want to keep.

Use the primary checkout with standard Git hooks. Linked worktrees and external
hook directories are unsupported. An existing plugin at the same path with
different content causes a conflict. If you keep customized agent snapshots,
merge the new tool instructions yourself. The plugin expects OpenCode v1 hooks.
Other clients and plain IDE chats are outside capture.

## Offline verification

From the Cognate checkout, run the following with Python and Git. Node.js
enables the adapter test. It supplies a simulated OpenCode host and exercises
the installed JavaScript, subprocess, zipapp, SQLite store and a real Git hook.

```sh
python3 -m unittest discover -s tests -p test_decisions.py -v
```

For a live check, use the README example. Confirm the proposal is visible
after switching roles, the delegated choice is limited to its own topic,
and the commit view includes only the attached changes. If no notes appear,
check the active role, the tool history, and `decisions list` for paused state.
