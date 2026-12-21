---
description: Research impactful quantitative-macro papers and (re)build knowledge/reading-list.md
---

Crawl the literature and extend the knowledge base.

Scope (`$ARGUMENTS`, optional): a family (term_structure | credit | dsge | nowcasting)
or a theme. If empty, refresh all families.

Steps:
1. Run web searches across the in-scope families. Prioritize seminal/canonical papers,
   Fed / BIS / ECB working papers, and notable 2023-2026 advances. Favor primary sources
   (NBER, journals, central-bank working papers) over secondary summaries.
2. For each strong hit capture: full citation, link, one-line contribution, model class,
   key assumptions, data used, and the specific reproducible result.
3. Merge into `knowledge/reading-list.md` grouped by family. Mark new additions; never
   duplicate. Rank by reproduction value for a buy-side credit/rates desk.
4. Flag papers worth a deep note as candidates for `/add-paper`.
5. When a claim rests on a paper, include an exact quote (user preference).

Do not implement models here -- this command only updates the knowledge base.
