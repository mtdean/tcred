"""Text → numbers: the shared pieces for every unstructured source.

`clean` (PDF repair, sentences, boilerplate), `topics` (topic tags and
up/down direction), `scoring` (FinBERT with a pinned revision and an on-disk
cache), and `beige_book` (district splitting). The work-side transcript job
copies this package so both sides score text the same way (docs/STATUS.md §6).
"""
