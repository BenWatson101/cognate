---
name: ui-verification
description: Verify any newly created or changed runnable UI in a real browser with the official Playwright CLI. Use for pages, components, interactions, responsive layouts, and visual changes before reporting implementation complete.
---

# UI verification

When you create or change runnable UI, load the `playwright-cli` skill as well.
Start the application using its normal development command and exercise the
affected screen in a real browser through Playwright CLI. Check the main user
flow, a narrow viewport, keyboard interaction, and visible loading, empty, and
error states where those states are part of the change. Inspect console errors
and the page snapshot; use screenshots when visual appearance matters.

Fix problems found, then repeat the affected checks. Report the commands and
flows you tested, the result, and any specific check that could not run. A
static file read or a build passing alone does not establish UI behavior.

This skill applies to Architecture Partner and Vibe Coder handoffs as a
verification requirement for their worker, and directly to Implementer and
Implementer Worker when they edit UI. Keep the implementation scope within the
user's authorized work.
