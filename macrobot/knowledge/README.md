# Knowledge Base

The living record of the research the bot is built on. The goal is not a bibliography —
it is an **engineering brief per paper**: enough that a model can be reproduced from the
note alone.

## Layout
- `reading-list.md` — curated, annotated index of impactful papers, grouped by family.
  This is the crawl output and the entry point.
- `papers/<slug>.md` — one note per paper Claude has studied in depth, using the
  template below.

## Workflow
- `/crawl-knowledge` — (re)build / extend `reading-list.md` from web research.
- `/add-paper <ref or url>` — produce a deep `papers/<slug>.md` note for one paper.

## Per-paper note template
Each `papers/<slug>.md` must contain:

```markdown
# <Title> (<Authors>, <Year>)

**Citation:** <full citation>
**Link:** <url / DOI>
**Family:** term_structure | credit | dsge | nowcasting | other
**Status:** to-read | summarized | reproduced

## One-line contribution
<what it changed>

## Model
<the actual model: state/observation equations, key equations, notation>

## Key assumptions
<priors, functional forms, identification — quote the paper exactly where it matters>

## Data
<series, sample period, frequency, source, transforms>

## Results to reproduce
<the specific numbers / figures / stylized facts our test will target, + tolerance>

## Reproduction notes
<estimation method, gotchas, what `macrobot` module implements it>

## Relevance to credit / rates
<why a buy-side credit desk should care>
```

## Standard of evidence
Per user preference: when a note states a claim that rests on the paper, include the
citation **and an exact quote**. Distinguish what the paper says from our interpretation.
