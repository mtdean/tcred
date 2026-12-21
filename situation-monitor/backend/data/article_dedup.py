"""
backend/data/article_dedup.py — token-set similarity dedup over recent articles.

The original feed pipeline dedupes by URL hash, so the same story from Reuters
+ WSJ + a blog shows up three times. This pass groups them by title similarity
within a recent window, picks a primary per cluster, and marks the rest as
duplicates so /api/articles can hide them by default and show "+N sources"
instead.

Algorithm:
  1. Pull recent articles (last `window_hours`, default 72).
  2. Normalize each title:
        - lowercase
        - strip publisher suffix ("- Reuters", " | WSJ", " — Bloomberg", ...)
        - collapse punctuation
        - drop stop words
     The token set is what we compare on.
  3. Cluster: for each unclustered article (in published-time order), find any
     earlier clustered article whose token Jaccard ≥ THRESHOLD. If found, join
     that cluster; otherwise start a new one. Empty token sets are skipped
     (each gets a degenerate single-member cluster keyed by its own id).
  4. Pick a primary per cluster:
        - highest relevance_score
        - tie-break: earliest published_at
        - tie-break: lowest id (deterministic)
     Every other member's `duplicate_of` is set to the primary's id;
     `cluster_id` is the same for every member.

This is deliberately cheap. No embeddings, no external APIs. It catches the
common case — same wording across reposts — and misses the harder case of
paraphrased headlines, which is the right floor for a personal dashboard.
"""

from __future__ import annotations

import logging





from cache import db

logger = logging.getLogger(__name__)

def annotate_with_sources(rows: list[dict]) -> list[dict]:
    """Attach n_sources + other_sources (feed_name list) to each primary row.

    `rows` are articles already loaded by the caller. We look up siblings via
    their cluster_id in one batched query, then fold the counts back in.
    """
    cluster_ids = {r["cluster_id"] for r in rows if r.get("cluster_id")}
    if not cluster_ids:
        for r in rows:
            r["n_sources"] = 1
            r["other_sources"] = []
        return rows

    placeholders = ",".join("?" * len(cluster_ids))
    with db.get_conn() as conn:
        sib = conn.execute(
            f"SELECT id, cluster_id, feed_name FROM articles "
            f"WHERE cluster_id IN ({placeholders})",
            list(cluster_ids),
        ).fetchall()

    by_cluster: dict[str, list[dict]] = {}
    for s in sib:
        by_cluster.setdefault(s["cluster_id"], []).append(dict(s))

    for r in rows:
        cid = r.get("cluster_id")
        siblings = by_cluster.get(cid, [])
        r["n_sources"] = max(len(siblings), 1)
        r["other_sources"] = sorted({
            s["feed_name"] for s in siblings if s["id"] != r["id"]
        })
    return rows
