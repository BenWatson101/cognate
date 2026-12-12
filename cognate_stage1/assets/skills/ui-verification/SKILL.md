---
name: ui-verification
description: Verify any newly created or changed runnable UI in a real browser with the official Playwright CLI. Use for pages, components, interactions, responsive layouts, and visual changes before reporting implementation complete.
---

# UI verification

When you create or change runnable UI, load the `playwright-cli` skill as well.
Use its command reference, but in a Cognate-initialized project run every
Playwright CLI command through Cognate's wrapper instead of invoking
`playwright-cli` directly from the agent shell. This avoids a known Windows
OpenCode hang when the browser daemon inherits terminal handles.

From the repository root, use a unique named session for each verification run
(replace `ui-check` with your own name):

```sh
python .cognate/cognate.py playwright -- -s=ui-check open about:blank
python .cognate/cognate.py playwright -- -s=ui-check goto http://localhost:3000
python .cognate/cognate.py playwright -- -s=ui-check snapshot
python .cognate/cognate.py playwright -- -s=ui-check close
```

Use the actual application URL/port. The wrapper defaults to managed Chromium
for open; explicit browser or config options override it. It returns original
CLI output and status, with a 20-second timeout per invocation. For longer
operations use `playwright --timeout 120 -- ...` and set the shell-tool timeout
above that bound (allow at least ten extra seconds). Do not use interactive or
indefinite commands through the wrapper. Start the application separately using
its normal development command with detached output or an existing dev server;
confirm HTTP readiness with a bounded check before navigation. Do not run a
foreground server in a blocking tool call.

If open times out or fails after reporting a browser PID, inspect the same
session via the wrapper's list or snapshot command before retrying. Do not
blindly replay actions with side effects. Close only your named session after
verification, including on failure; never use kill-all to recover one session.
If a wrapper is missing or still hangs, report the exact error, command and
working directory; do not silently fall back to the known problematic direct
invocation. Do not kill unrelated browser processes or servers.

Exercise the affected screen in a real browser through Playwright CLI. Check the main user
flow, a narrow viewport, keyboard interaction, and visible loading, empty, and
error states where those states are part of the change. Inspect console errors
and the page snapshot.

## Visual critique of the rendered UI

For new screens, layout/style changes, redesigns and visually meaningful
interaction changes, capture actual Playwright screenshots at the relevant
desktop and narrow viewport sizes. For purely behavioral fixes, capture the
affected state when visual evidence is useful rather than running a full
design review. Use the wrapper for screenshot and viewport commands as well.
Read the official skill for exact command syntax; do not bypass the wrapper.

Open and inspect the resulting image using an available image-capable tool.
A screenshot path, DOM snapshot, or successful command alone is not visual
inspection. If your tools or model cannot view images, explicitly mark visual
critique unverified and report the screenshot path for human review. Never
claim to have seen an image you could not inspect.

Critique the actual render against the brief and existing design system:
- hierarchy and primary task: is the first useful action obvious?
- typography, alignment, spacing, density and contrast;
- responsive overflow, wrapping, clipping, awkward gaps and visual balance;
- realistic long/empty/error content and meaningful interactive states;
- unnecessary decoration or repetitive generic layouts that obscure the task.

Distinguish subjective preferences from demonstrated usability defects.
Prioritize the most consequential in-scope problems; make a bounded correction
pass, recapture affected views, and compare. Do not redesign unrelated screens
or invent behavior. If additional issues need architecture or wider scope,
report them instead of changing them.

Include inspected screenshot paths, viewport/state, actual findings and fixes
(or an explicit reason for no changes) in the completion report. A screenshot
is not proof of accessibility or interaction behavior; run those checks
separately. Avoid committing screenshots unless the project asks for them.

Fix problems found, then repeat the affected checks. Report the commands and
flows you tested, the result, and any specific check that could not run. A
static file read or a build passing alone does not establish UI behavior.

This skill applies to Architecture Partner and Vibe Coder handoffs as a
verification requirement for their worker, and directly to Implementer and
Implementer Worker when they edit UI. Keep the implementation scope within the
user's authorized work.
