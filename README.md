# Cognate

Cognate connects an OpenCode conversation to the code that lands in Git.
Use **Classmate** to think through a design and **Builder** to implement it in
the same session. The existing four-role Stage 1 setup remains the default.

## Try the decision workflow

From this checkout, point Cognate at a trusted Git repository. Start with
a disposable project if you want to inspect the generated files first.

```powershell
py .\cognate.py init C:\path\to\project --decisions --no-interviews --non-interactive
cd C:\path\to\project
opencode
```

Use `python3` on Linux or macOS. Requires Python 3.10+, Git and OpenCode v1
(adapter targets v1.18.35). The plugin uses the host's `@opencode-ai/plugin`
package and launches `py -3` on Windows or `python3` elsewhere. It uses the
model you select in OpenCode. There is no additional model service to configure.
Restart OpenCode after initialization.

1. Start in **Classmate**. Try “What if we supported L-shaped rooms?” Pressure-test
   the idea and make a choice such as “Let's use a rectangle with a cutout.”
2. Switch to **Builder** in the same session. Delegate only what you want, e.g.
   “Figure out the snapping math yourself.” Review its plan. Builder is instructed
   to stop at consequential questions outside that scope.
3. After verification, Builder attaches the changed files to their choices.
   Review the diff and commit as usual. Inspect the history from the project root.

```powershell
py .cognate/cognate.py decisions list --markdown
py .cognate/cognate.py decisions list --commit HEAD --markdown
py .cognate/cognate.py decisions pause
py .cognate/cognate.py decisions resume
```

Omit `--markdown` for JSON. Use `--session ses_...` to filter. Redirect Markdown
to a file to share it after review. [Decision capture](DECISIONS.md) explains
what gets saved, what can be missed, and how to try the workflow offline.

This is an opt-in, project-local setup. It skips browser and skill provisioning,
preserves existing role files, and remembers the selection on re-init.
Existing Stage 1 roles can coexist. If you previously selected global agents,
pass `--agents local` too. To keep existing interviews, omit `--no-interviews`.
Both workflows support the optional Hermes configuration below.

## Install Stage 1

Requires Python 3.10+ and Git. OpenCode is needed to use the roles; Hermes is
needed for interviews. Node.js 20+ and npm are required during `init` to
provision the official Playwright CLI and a browser. On Windows, use Git for
Windows. Browser provisioning may download files and needs network access on
first use.

```powershell
cd "C:\path\to\cognate"
py .\cognate.py install
$cognate = Join-Path $env:LOCALAPPDATA 'cognate\cognate.pyz'
py $cognate init C:\path\to\your-repository
py $cognate doctor --repo C:\path\to\your-repository
```

`init` prompts for OpenCode placement (local, global, none), an available
Hermes profile or disabled interviews, post-commit interviews, and AI
provenance when run in a terminal. For scripts, supply choices explicitly:

```powershell
py $cognate init C:\path\to\repo --agents local --hermes-profile executor --interviews --provenance --non-interactive
```

Use `--no-interviews` to initialize without Hermes. You can later run:

```powershell
py $cognate configure hermes --repo C:\path\to\repo --profile executor
py $cognate configure hermes --repo C:\path\to\repo --disable
```

`hermes profile list` supplies the available names. Cognate invokes Hermes
configuration with `hermes -p <selected-profile>` and stores the choice under
the repository's Git directory. It never changes the sticky default profile.
The chosen profile's gateway must be running and reachable. When Hermes serves
named profiles through its default-profile multiplexer, Cognate installs a
profile-bound subscription in Hermes' existing hot-reloaded webhook store. It
uses the default listener's port and
`/p/<profile>/webhooks/cognate-commit-review-<profile>`.
Otherwise it uses the selected profile's webhook port. A failed delivery stays
queued.

## Repository layout

- `.opencode/agents/` gets local snapshots of Architecture Partner, Vibe Coder,
  Implementer, and Implementer Worker by default. Re-running `init` never
  overwrites an existing role file, including user model/provider edits.
- `.agents/skills/` gets independent snapshots of the bundled skills, the
  official Playwright CLI skill, and `ui-verification`. Re-running `init` keeps
  each existing skill directory as-is, including user edits. The generated
  `.playwright/cli.config.json` is likewise kept if it already exists.
- `.cognate/cognate.py` runs the repository's installed CLI archive. The
  `.cognate/intent-store/` client and OpenCode `/intent-dump` command remain
  available. Intent records, AI architecture records, and consumed provenance
  under `.cognate/` may be committed for collaborators.
- `.git/cognate/` holds the local CLI archive, settings, queued commit events,
  pending contribution claims, pending intent dumps, and the review bookmark.
  This state is machine-local and is not committed.
- `.git/hooks/post-commit` is Cognate's thin wrapper. If an unrelated hook
  existed, Cognate saves its exact bytes and mode, runs it, and preserves its
  exit status. The Cognate action never fails a commit when Hermes is missing.

`core.hooksPath` is reported as a conflict when interviews or decisions are enabled. Cognate
does not overwrite a shared hook directory. Existing Cognate Stage 1 intent
records remain in place on re-init. Its old Git exclude block is removed so
records can be versioned; pending dumps and the bookmark are copied to
Git-local storage. The old source files are left for inspection.

## Skills and UI verification

The [skill catalog](SKILLS.md) describes each bundled skill, its source and
known dependencies. The `research` skill is available on demand to all four
roles and as `/research` in OpenCode; it adds no external service. The Architecture Partner loads
`collaborative-architecture-reasoning` for substantive architecture discussions:
it helps discover domain boundaries, challenge assumptions, and converge on the
next implementable slice without taking ownership away from the user.
`init`
invokes the official `@playwright/cli` package in
an isolated temporary workspace, installs its current `.agents` skill, and
explicitly provisions managed Chromium, and verifies opening, snapshotting,
and closing a named browser session. It copies the official skill and browser
configuration into the repository. Cognate's wrapper isolates subprocess
handles and waits for the short-lived CLI invocation rather than daemon output
EOF, working around the Windows OpenCode 1.x shell hang. The browser remains
available between calls. No Playwright APIs are reimplemented. The CLI is installed with npm
globally when absent; it must remain on `PATH` when OpenCode runs. Cognate
does not generate `opencode.json` or `opencode.jsonc`. Role files retain
role-specific edit limits where specified and the Architecture Partner and Vibe
Coder's worker delegation approval. Implementer inherits OpenCode's edit
default. Architecture Partner and Vibe Coder both inherit OpenCode's bash
default so they can inspect the repository and run checks. The roles omit
`bash: ask` and all wildcard task denials; OpenCode's native defaults apply to
omitted permissions.

All four roles automatically load `ui-workflow` for relevant UI work. It
routes to specialists based on task intent, without loading every skill or
changing the role's architecture ownership. New visual work uses design
guidance; component work uses engineering guidance; interaction polish can
use Emil Kowalski's design-engineering skill; scoped audits use Vercel's pinned
guidelines. Standalone HTML artifact work can still use `claude-design`.
Backend-only work does not require UI design skills.

Implementer and Implementer Worker load `ui-verification` and `playwright-cli`
for runnable UI changes. They exercise affected flows, check narrow viewports
and keyboard behavior, and for visually meaningful changes inspect actual
screenshots, critique the render and recapture after scoped fixes. Screenshot
inspection must be reported as unverified if the model cannot view images.
Architecture Partner and Vibe Coder include selected specialists and checks
in authorized UI implementation handoffs. OpenCode discovers the skills on
demand from `.agents/skills/` for every project-local role. This is prompt
routing, not a deterministic enforcement engine.

Existing projects: after rebuilding the archive and re-running init, manually
merge the updated role snapshots and the existing `uiux`, `ui-verification`,
and `frontend-ui-engineering` skill files (including `uiux/references/`).
The three new skill directories are installed if absent. Preserve local
model/provider settings, skill edits and unrelated files.

From an initialized repository root, use the wrapper for every agent browser
command (the official command arguments follow `--`):

```powershell
python .cognate/cognate.py playwright -- -s=cognate-diagnostic open about:blank
python .cognate/cognate.py playwright -- -s=cognate-diagnostic goto https://example.com
python .cognate/cognate.py playwright -- -s=cognate-diagnostic snapshot
python .cognate/cognate.py playwright -- -s=cognate-diagnostic close
```

The wrapper defaults to managed Chromium for open unless a browser or config
is explicitly supplied. It preserves CLI output and exit status, with a
20-second command timeout (exit 124; the named session may survive). Use
`playwright --timeout 120 -- ...` for longer operations. The outer OpenCode
shell timeout should be at least ten seconds longer than the wrapper timeout. Do not retry blindly after a
timeout: inspect the named session first. This is a compatibility workaround,
not a verified upstream fix. Run the four-command test in OpenCode on Windows
to confirm it resolves the hang. To upgrade an existing global Playwright CLI,
run `npm install -g @playwright/cli@latest` and re-run Cognate init; merge new
official skill files manually if necessary. This does not auto-upgrade npm.
For existing Cognate projects, rebuild and re-init the archive, then manually
merge the revised `ui-verification/SKILL.md` into the project snapshot. Existing
skill snapshots and browser configs are never overwritten automatically.

To change the library, add, edit, or remove a directory under
`cognate_stage1/assets/skills/`. Each skill needs `SKILL.md` with a valid
`name` matching its directory and a `description`. Keep its references,
scripts, assets, license and attribution alongside it. Then run
`python cognate.py install` to rebuild the installed CLI archive. New `init`
calls receive the updated library. Existing project skill directories are
snapshots and are never synchronized automatically; copy changes into one
manually after reviewing its local edits. For existing repositories, re-run the rebuilt archive's `init` with your existing
configuration choices to install the new skill if absent. Manually merge the
updated `cognate_stage1/assets/opencode/architecture-partner.md` into your
selected local or global agent snapshot, preserving model/provider settings and
custom edits; `init` deliberately does not overwrite it.
Removing a bundled skill stops
future installs and does not delete existing project snapshots. Repository
`uninstall` likewise preserves project skills and agent role snapshots.

An older Stage 1 repository with an installed hook needs an explicit Hermes
choice on its first redesign re-init. Cognate reports this instead of silently
disabling its interview. The older global route and agent files remain in
place until Cognate is removed with `uninstall-global`; the new `install`
command does not silently change the default Hermes profile.

## Delegated agent lifecycle

Architecture Partner and Vibe Coder load `delegation-recovery` before
delegating or recovering workers. Say "delegate/start" for a newly authorized
worker, "interrupt/pause" to stop without losing history, "resume the original
worker" (or "continue their work") to reuse its session, "replace the worker"
for an explicitly authorized fresh session retaining existing files, "restart
the task" to reconsider with a fresh worker, or "cancel/abandon" to stop and
not resume. None of these words bypasses existing permission gates or authorizes
deleting sessions, rolling back files or killing unrelated processes.

If Task cancellation hides the child ID, use OpenCode's native child UI or:

```powershell
python .cognate/cognate.py session children --parent ses_PARENT
```

Run from the exact project directory with the verified current parent ID.
The read-only helper supports the OpenCode v1.18.35 session schema; it returns
direct child metadata only, never messages or live status from SQLite.
Use `--db <verified-path>` for a nondefault database, or
`--server http://127.0.0.1:PORT` for the known active local v1 server.
The API source can report busy/retry/idle/not-listed; verify the active
server/workspace and activity in the live UI before resuming if uncertain.
Never assume a missing status entry proves idle on a different server.

Recovery validates direct-child identity and requires a stopped worker before
resuming using native Task's task_id. Missing/stale/ambiguous IDs do not
authorize replacement. OpenCode may create a fresh session when a stale ID
is supplied, so verify the returned ID as well. This is a prompt-driven
guardrail and read-only discovery utility, not atomic session enforcement
or a patch to OpenCode. Interrupt with OpenCode's native controls.

After updating an existing project, re-init the archive and manually merge
the Architecture Partner and Vibe Coder role snapshots to enable the new
policy; the new skill is installed if absent. Preserve custom model/provider
settings.

## AI provenance workflow

The Implementer and Implementer Worker record their own AI contribution after
code edits. A direct Implementer example:

```powershell
python .cognate/cognate.py contribution add --architecture-owner human --role implementer --intent "add task filtering" --files "src/tasks.py,tests/test_tasks.py"
```

The command returns a pending ID. If the files change, call it again with
`--id <pending-id>` to refresh the snapshot. For AI-owned architecture, Vibe
Coder first saves a declared design via `architecture put --id <id> --file
<design.md>`, then hands the ID to Implementer Worker. A pending contribution
remains pending until a commit has the same base SHA, covers the claimed file
set without overlapping claims, and contains those exact Git blob contents.
Unmatched work is never attributed automatically. Cognate metadata is a
workflow claim, not cryptographic authorship proof.

The interview reads the exact commit diff, consumed provenance, any AI design
record, prior rationale, pending intent dumps, and the review bookmark. It
asks about human-owned decisions and audits AI-owned design against the
declared boundary. It writes no rationale until the user answers. Legacy
interviews use a human default as a working assumption. With decision capture
enabled, missing evidence leaves authorship unknown.

## Operations

```powershell
py $cognate retry C:\path\to\repo
py $cognate doctor --repo C:\path\to\repo
py $cognate uninstall C:\path\to\repo
py $cognate uninstall-global
```

`retry` sends queued exact-SHA events after the selected Hermes gateway
returns. `doctor` reports missing programs, changed files, hook problems,
profile route or gateway problems, and queued events. Repository uninstall
restores a previous hook and removes only unchanged Cognate runtime files.
It preserves local role snapshots, architecture and rationale records,
pending work, and queued commits. Global uninstall removes unchanged Cognate
runtime/profile assets and restores Hermes settings that Cognate changed;
modified assets produce a conflict instead of being deleted.

On Windows, each commit event has its full SHA as a stable delivery ID. Cognate
retries a transiently failed delivery in a detached process, so the Git commit
does not wait for Hermes. After Hermes saves its reply, Cognate opens that
session in Hermes Desktop using the installed `hermes://` handler. Hermes
Desktop must be installed and its URL handler registered for automatic opening.
On Windows, `doctor` reports a missing URL handler.
If it is not available, the interview remains in the selected profile's session
store: run `hermes -p <profile> sessions list`, then open the session in Hermes.
If the gateway stays unavailable, the event stays in `.git/cognate/queue/`;
`cognate retry <repo>` sends it later. The webhook route itself keeps Hermes'
supported `log` delivery mode because Desktop is not a webhook delivery target.

## Verification and limits

The integration suite initializes two independent repositories, uses real
Git post-commit hooks, checks offline queueing, prior hook preservation,
local snapshot idempotency, optional global roles, AI architecture records,
exact commit provenance matching, rationale retrieval, and safe repository
uninstall. The Hermes profile routing test verifies explicit `-p` use without
changing a real profile. Live delivery depends on the selected profile's
gateway and network state; run `doctor`, restart that profile's gateway after
installing a new route, then `retry` queued commits. Hermes may need a desktop
session to complete the interview, and Cognate cannot create user rationale
without the user's answers.
