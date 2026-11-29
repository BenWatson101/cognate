# Human-readable artifact model

An experience is a stable design area: a workflow, screen family, component or
application. Its workspace is mutable ordinary files under
`.cognate/ux-store/workspace/<key>/`. A version is an immutable publication under
`artifacts/<key>/v<N>/`. See the
project's `.cognate/ux-store/QUICKSTART.md` for lifecycle and review semantics,
if that optional service is installed.

Required files:

- `mock/index.html`: clickable, realistic HTML with local CSS/JavaScript/assets.
  Browser-native code only, no framework requirement, build, installation, CDN,
  external fonts, remote requests, analytics, real backend or secrets.
- `design.md`: intended user and goal, scope, direction, hierarchy, surfaces,
  workflow, navigation, decisions, limitations and intentional omissions.
- `inventory.md`: screens, dialogs, panels, destinations, major components,
  transitions and entry/exit points.
- `interaction-map.md`: each meaningful control's ID, surface, visible label,
  type, intent, trigger, preconditions, immediate feedback, state transition,
  data read/written, implied capability, failure, accessibility, mock support,
  unresolved questions and optional known/proposed/unresolved interface.
- `state-coverage.md`: meaningful states for each declared screen, with deliberate
  exclusions and accessibility/responsiveness observations.

Use `data-ux-screen="booking.review"` on surfaces and
`data-ux-interaction="booking.submit"` on meaningful controls. IDs are unique across
the version. The Markdown inventory, interaction map and coverage use exact IDs
in backticks; reserve backticks in those documents for these IDs. An intentionally
omitted inventory/map entry must say `not-in-mock` on the same line. Intentionally
static controls use `data-ux-static="reason"` and a visible static/prototype label.
Document disabled controls' enabling conditions. These conventions allow reliable
coverage checks without pretending to understand arbitrary JavaScript.

Use relative assets within each file's directory or descendants; parent traversal
is deliberately rejected. Inline scripts/styles are supported by the preview CSP,
but network connections and embedded frames are denied. Review untrusted authored
content before opening it. Static scanning cannot prove absence of obfuscated code.

Optional flow diagrams, copy inventories, design tokens, accessibility/research
notes, alternatives, SVG and local raster assets should add useful information;
they never replace the readable core. Tokens are optional consistency aids, not a
mandatory house style. Keep all required meaning in Markdown; JSON is not a
substitute. Remove every `UX_SCAFFOLD` marker before publication.

The service owns manifests and published directories. For restore, integrity checks
or interrupted-publication recovery, follow the UX-store quickstart and its targeted
API lookup before operating on stored artifacts.
