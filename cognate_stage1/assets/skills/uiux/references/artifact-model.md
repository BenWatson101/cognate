# Lightweight design artifacts

A design artifact is optional communication material: a sketch, a clickable
prototype, or a short written description of an experience. Use the existing
project's location and format. Do not impose a file structure or lifecycle.

For a complex flow, capture only the information needed to understand it:
- user goal, scope, hierarchy, visual direction and intentional omissions;
- screens, entry/exit points, dialogs, navigation and key components;
- important controls, intent, preconditions, feedback, state transitions,
  data implications, failures, recovery and accessibility;
- meaningful loading, empty, populated, disabled, error and success states;
- assumptions, limitations and unresolved behavior or interface choices.

A standalone mock should use realistic content, make simulated behavior clear,
and avoid real credentials, destructive actions or unnecessary remote requests.
Label static controls rather than suggesting they work. Prefer local assets and
accessible native controls. Use a diagram or short notes instead of a mock if
that communicates the decision better.

Verify the artifact against the actual user flow. Do not mistake a prototype's
local state for a production guarantee. Design notes do not grant authority to
implement or alter public contracts.
