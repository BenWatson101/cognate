---
name: ui-workflow
description: Route UI planning, implementation, fixes, visual polish and reviews to the smallest useful set of Cognate UI specialist skills; require browser verification for runnable UI edits.
---

# Context-sensitive UI workflow

Use the skill tool to load named specialists before their relevant work. The
user does not need to name them. Select based on task intent and project
context, not mere keywords. Do not load every skill, create a mandatory design
phase, or perform unrelated audits for small changes. Reuse already-loaded
skills. If a named skill is missing, state that once, continue with available
guidance, and report the gap. Do not install external skills automatically.

## Route by work

| Work | Load when relevant |
| --- | --- |
| New workflow, screen family, ambiguous product UX | uiux; frontend-design if establishing visual direction |
| New interface or requested visual redesign | frontend-design; frontend-ui-engineering before edits; uiux if flows/states are unsettled |
| Existing component, responsive layout, or UI bug | frontend-ui-engineering; preserve existing visual system |
| Motion, gestures, transitions, popovers, tooltips or interaction polish | emil-design-eng; apple-design for physical gestures, springs or explicitly Apple-inspired motion |
| UI code audit, accessibility or substantial UI implementation review | web-design-guidelines; review the affected files, not the entire repo by default |
| Standalone HTML artifact, deck, storyboard or explicitly requested design variations | claude-design only if appropriate for that artifact; not a default website implementation skill |
| Backend-only or non-UI work | No UI specialists |

For runnable UI edits always load ui-verification (which loads playwright-cli).
For substantial visual work, use its screenshot critique and scoped correction
pass. For a review-only request, inspect the render if possible and report
findings without editing unless authorized. Use web-design-guidelines for
substantial changes or explicit audits; a tiny presentation fix does not
require a full audit. Use the project's conventions instead of inventing a new
design system for a bug fix. A backend change affecting visible behavior may
need a UI smoke check without requiring aesthetic design.

## Role boundaries

Architecture Partner and Vibe Coder use planning/review specialists when
relevant and communicate selected skills, protected contracts and verification
requirements in approved worker handoffs. Implementer and Implementer Worker
load implementation specialists before UI edits and verify before completion.
All roles retain their existing ownership, edit restrictions and authorization
requirements. Visual details within an approved scope are ordinary reversible
implementation choices (spacing, typography, color, motion, component styling).
Do not silently change product flows, shared state, public APIs, data semantics,
permissions, persistence, failure guarantees or architecture. Escalate those
choices according to the current role. Never interpret a skill as permission
to install packages, edit files, delegate or widen scope.

When instructions conflict, explicit user requirements, existing project
contracts, accessibility and role boundaries take precedence over aesthetic
preferences. Treat specialist suggestions as lenses, not blanket mandates.

For nontrivial UI work, briefly name the skills actually loaded and why in the
handoff or completion report. Report skipped or blocked verification honestly.
No artificial requirement to narrate every tool call.
