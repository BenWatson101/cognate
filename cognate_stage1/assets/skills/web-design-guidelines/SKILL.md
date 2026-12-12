---
name: web-design-guidelines
description: Review affected web UI files for Vercel Web Interface Guidelines compliance, including accessibility, forms, focus, interaction, performance and responsive behavior.
---

# Web interface review

Read the bundled [Vercel guidelines](references/command.md) before review.
Inspect the user-requested files or, when routed by Cognate, the relevant
changed UI files inferred from the current scope. Ask only if the scope
cannot be established. Do not fetch updated rules at runtime.

Apply relevant guidelines in context. Report actionable findings by file and
line with severity and concise correction. Distinguish actual violations from
optional preferences and inapplicable framework examples. Honor project
contracts, native semantics and accessibility; do not change state ownership,
APIs, dependencies, or behavior merely to match a suggestion. Review-only
requests do not authorize edits. Browser checks remain a separate responsibility.

Source: Vercel's MIT-licensed Web Interface Guidelines, pinned to
https://github.com/vercel-labs/web-interface-guidelines/blob/434b7f91364665f2f733b310ec54809bf8f37937/command.md.
Cognate's routing wrapper is original; the pinned reference is reproduced
with its accompanying license. The upstream agent-skills wrapper was not copied.
