---
description: Produce a deep, reproduction-ready note for a paper AND update the consolidated learnings filing
---

Create or update `knowledge/papers/<slug>.md` for the paper in `$ARGUMENTS` (a citation,
title, or URL), then refresh `knowledge/consolidated-learnings.md`.

## 1. Deep note  ->  knowledge/papers/<slug>.md
Locate the primary source (working-paper PDF / journal / NBER) and read it. Fill the
per-paper template from `knowledge/README.md`: contribution, model (state/observation
equations with notation), key assumptions (with exact quotes), data (series, sample,
frequency, transforms), results-to-reproduce (specific numbers + tolerance), reproduction
notes, relevance to credit/rates. Set `Family:` and `Status:` correctly. Map it to the
`macrobot` module that will (or does) implement it.

Every note MUST end with a **Plain-English filing** section written so a bachelor's-in-
economics reader can follow it, with three labelled parts:
- **Core assumptions (in words)** — the modeling assumptions, no jargon.
- **Core modeling technique (in words)** — how it's actually estimated/computed.
- **How to read the output** — what each output means and how to act on it.

When a claim rests on the paper, include an exact quote (user preference).

## 2. Consolidated filing  ->  knowledge/consolidated-learnings.md
Always update this file in the same run so learnings accumulate across papers:
1. **Upsert** this paper's entry under "## 2. Filing entries (per paper)" — the condensed
   core-assumptions / core-technique / output-interpretation bullets (mirror the plain-
   English filing). If the paper is already filed, update its entry in place.
2. **Revisit "## 1. Cross-cutting synthesis"** — fold in any new theme this paper adds to
   the assumptions / techniques / interpretation groupings; keep it tight, don't duplicate.
3. Bump the `Last updated:` date and the `Papers filed:` count in the header.
4. Add anything unresolved to "## 3. Open questions".

Output a one-paragraph summary to the user of what was filed and how it changed the
cross-cutting synthesis. Do not implement models here — that is `/build-model`.
