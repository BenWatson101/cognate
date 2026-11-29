# From intent to a reviewable experience

Start with the user's goal, the decisions they must make, task frequency, cost of
mistakes, device/input constraints and recovery needs. Choose the smallest set of surfaces that makes the
important workflow and its consequences reviewable. Keep unresolved product
choices visible instead of inventing decisions to finish the mock.

For existing products, retrieve approved UX and behavioral contracts. Separate
current implementation, contractual constraints and desired improvements. Source
inspection is useful when compatibility or current behavior matters; incidental
implementation limitations do not automatically become design requirements.
Retrieve memory for rationale, preferences and constraints, but put critical
constraints directly into the design documents so the version stands alone.

Declare a visual direction in design.md: palette, typography roles using local or
system fonts, spacing rhythm, layout, density, component character, motion,
one signature element and deliberate restraint. Match these choices to content
priority and use conditions. Do not start by decorating a generic dashboard.
Excessive gradients, arbitrary glass, cards around every section, oversized empty
metrics, default purple/blue palettes, inconsistent radii, fake charts and
gratuitous animation often conceal missing product decisions; they are warning
signs rather than universal bans.

Decide the primary action, navigation, progressive disclosure, validation timing,
loading feedback, destructive confirmation, cancellation, error recovery,
keyboard/focus movement, narrow layout and empty-state guidance. Use realistic
domain language and varied content lengths: density, truncation, sorting,
pagination, exceptional values and ambiguous terminology reveal data requirements.
Avoid lorem ipsum and meaningless placeholder metrics.

Iterate in the workspace. Validate and exercise intended flows, responsive layouts
and keyboard behavior. A static pass cannot establish interaction quality. Compare
the mock with readable design documents and make limitations visible in both.
Capture capability and data implications without forcing every control into an
HTTP route. For artifact lifecycle and rationale links, use the
project's `.cognate/ux-store/QUICKSTART.md`, if that optional service is installed.
