---
name: research
description: Investigate a repository's software, product, or architecture question with traceable evidence. Use when comparing technical options, checking current APIs or standards, validating assumptions, or gathering facts that could change a design or implementation decision.
metadata:
  opencode/slash: "true"
---

# Research

Answer a specific question well enough to support the next decision. Match the
depth to the stakes; a narrow factual check does not need a long report.

## Investigation

1. State the question, the decision it informs, relevant repository constraints,
   and any version or time horizon. If these are clear from context, proceed.
2. Inspect the repository first when the question concerns this project: relevant
   code, tests, configuration, existing architecture records, and Git history.
   Distinguish observed project behavior from intended behavior in documents.
3. Use available tools to check external claims against the source that owns
   them: official documentation, specifications, release notes, source code,
   maintainer discussions, or published data. Check dates and versions when
   behavior may have changed. Use community reports to find practical failures,
   then verify consequential claims independently where possible.
4. Search for disconfirming evidence and material limitations. For comparisons,
   choose criteria from the user's constraints before evaluating options, and
   apply the same criteria to each viable option, including the current approach.
5. Stop when the evidence is sufficient for the question. If a source or search
   tool is unavailable, say which claim remains unverified; do not fill the gap
   with a plausible citation or invented result.

## Synthesis

Give the answer first, followed by the smallest useful evidence trail. Link
specific claims to sources the user can open; cite repository paths or commands
for local findings. Separate observed facts, source claims, inference, and
uncertainty. Note meaningful disagreement, missing evidence, and conditions that
would change the conclusion. Do not treat a vendor's claim or one anecdote as a
neutral comparison.

For a design choice, present the viable options and their trade-offs in the
terms that matter to this project. Research informs architecture ownership; it
does not transfer it. Architecture Partner leaves consequential choices to the
user. Vibe Coder may choose within the user's delegated boundary. Implementer
uses research to resolve facts within its existing implementation scope.

Respond in conversation by default. If the user requests a durable research
brief, follow the repository's existing documentation convention and include
the question, findings, source links with access dates, trade-offs, and open
questions. A research brief is evidence, not an accepted architecture decision
or a substitute for Cognate's intent records.
