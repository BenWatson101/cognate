# Review interactions and states

For each meaningful control, answer what the user expects, what must already be
true, what feedback is immediate, which state changes, what data is read/written,
how it fails, whether retry/cancel/undo exists, what system capability it requires,
and how keyboard and assistive technology users operate it. Implement important
interactions locally; label deliberately static controls instead of creating dead
buttons for visual completeness. Keep interface names known/proposed/unresolved.

Consider meaningful states and their possible system implications: initial/first
use, loading and cancellation, empty, populated/success, partial data/failure,
validation, system errors,
permission denied, disabled/unavailable, destructive confirmation, optimistic
updates, conflicts, retry, offline/reconnect, long-running progress, timeout/expiry,
success confirmation and persistence across navigation. State coverage should
match risk and complexity; explain non-applicable states rather than filling a
boilerplate matrix with meaningless examples.

Use semantic HTML and correct button/link roles, meaningful headings, labels,
keyboard reachability, visible focus and logical focus order. Associate validation
errors with controls. Dialogs need entry/exit focus behavior, keyboard dismissal
where appropriate and restoration to the trigger. Review contrast, non-color status
cues, reduced motion, zoom/reflow and touch targets. Exercise these in the mock;
do not claim formal WCAG conformance from prototype static checks.

Record choices affecting contracts directly in the interaction map: commands,
fields, validation, permissions, filtering/sorting, pagination, streaming/progress,
cancellation, undo, autosave, concurrency, optimistic updates, error classification,
idempotency, persistence, notifications and accessibility with system implications.
Distinguish presentation-only or ephemeral local changes from shared/persistent
state, data access, domain guarantees and permission-sensitive behavior. A control
need not imply a contract or endpoint. Capability/data implications come first;
transport is optional until known.

Before presenting a candidate, compare the inventory, interaction map, state
coverage and actual mock. Check realistic long/empty/exceptional content, navigation
backtracking, repeated actions and recovery. Surface limitations and unresolved
questions in the design documents. Keep the distinction between simulated local
feedback and a real system guarantee explicit.
