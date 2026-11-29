---
description: Save this session's design intent as pending context for the next Cognate commit interview
agent: implementer
---

When this session contains an actual design discussion, summarize the decisions,
reasoning, alternatives, authorship and open questions in a temporary UTF-8 file.
Do not infer or invent rationale from code alone. Then run:

```text
python .cognate/cognate.py intent-dump --repo . --source opencode-implementer --summary "<one line>" --file <temporary file>
```

Report the returned pending ID. The dump has no commit SHA and is not an
architectural record. Hermes will reconcile it with an actual commit and the
user's answers before recording rationale. Delete the temporary file.
