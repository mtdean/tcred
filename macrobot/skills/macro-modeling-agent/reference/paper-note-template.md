# Paper Note Template

Save deep notes as `knowledge/papers/<slug>.md`. The goal is an **engineering brief**:
enough that the model can be implemented from the note alone. Every note ends with a
plain-English filing readable by a bachelor's-in-economics audience.

```markdown
# <Title> (<Authors>, <Year>)

**Citation:** <full citation>
**Link:** <url / DOI>
**Family:** term_structure | credit | dsge | nowcasting | other
**Status:** to-read | summarized | reproduced

## One-line contribution
<what it changed>

## Model
<state/observation equations, key equations, notation>

## Key assumptions
<priors, functional forms, identification — exact quotes where it matters>

## Data
<series, sample period, frequency, source, transforms>

## Results to reproduce
<specific numbers/figures/stylized facts the test targets, + tolerance>

## Reproduction notes
<estimation method, gotchas, which module implements it>

## Relevance to credit / rates
<why a buy-side credit desk should care>

## Plain-English filing  *(bachelor's-econ readable)*
**The question it answers.** <one or two sentences>
**Core assumptions (in words).** <no-jargon list>
**Core modeling technique (in words).** <how it's actually estimated/computed>
**How to read the output.** <what each output means and how to act on it>
```

After writing the note, **upsert** its condensed filing into
`knowledge/consolidated-learnings.md` (per-paper entry + cross-cutting synthesis), and bump
that file's `Last updated` / `Papers filed` header.
