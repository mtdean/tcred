# Architecture — synthesis layer

The synthesis layer reads model outputs and forms a **view**. Two functions
matter:

- `cross_model_coherence(...)` — pairwise checks across model families. When
  two reasonable models disagree, that's information.
- `regime_view(...)` — one-shot regime classification (credit / rates /
  employment) built from the headline signals.

Both live in `src/macrobot/synthesis/views.py`. Neither writes to the store —
**facts vs. views** is a strict separation. Model outputs are facts; synthesis
is a view computed on top, identifiable as such.

## Cross-model coherence

Idea: same question, two methods. If they agree, the call is robust; if they
disagree, you know which assumption to interrogate.

Current checks (each returns a `CoherenceCheck` with `name`, `passes`,
`metric`, `commentary`):

| Check                                | Compares                                              |
|--------------------------------------|-------------------------------------------------------|
| `short_rate_level`                   | SW model-implied short rate vs FFR                   |
| `curve_slope`                        | DNS slope factor vs `T10Y3M` direct                  |
| `stress_sign`                        | EBP probit vs yield-curve probit at the current date |
| `dns_vs_acm_curve_agreement`         | DNS fitted curve vs ACM fitted curve                 |
| `ap_vs_acm_expected_rate_agreement`  | Ang-Piazzesi `erate_120m` vs ACM `erate_120m`        |

The output is a list of checks, each `passes` ∈ {True, False, None} (None if
the data needed for the check is missing). Used as a sanity panel before
forming the regime view.

## Regime view

One frame: where are we? Each axis carries the *evidence stack*, not just a
label.

```python
@dataclass
class RegimeView:
    rates_regime: str          # accommodative_zlb | accommodative | neutral | tight | very_tight
    credit_regime: str         # easy | neutral | tight | stressed
    recession_regime: str      # low | elevated | high
    commentary: list[str]      # one-line rationales
    evidence: dict[str, float] # the numbers behind the labels
```

Each axis is a thresholded read on the underlying signals:

- **Rates**: Wu-Xia shadow rate (preferred when available; falls back to FFR
  in normal regimes) classified through the `ShadowRateConfig` thresholds.
- **Credit**: NFCI z-score with optional EBP overlay. NFCI takes the lead
  because it's a broader read; EBP adds a "credit-cycle" tilt.
- **Recession**: ensemble probability (`RecessionEnsembleModel.forecast`); if
  the ensemble isn't available, falls back to EBP-probit on its own.

The view also surfaces the **component disagreement** from the recession
ensemble — so a credit/rates desk can see when the ensemble call is unanimous
vs. split.

## Why we don't write synthesis back to the store

The forecast store is the truth table. Synthesis is a *derived* read, computed
fresh from current store state. If we cached synthesis we'd have two sources
of truth and they'd drift. The HTTP service computes synthesis on request; the
TCRED dashboard re-fetches it each render.

This split is the same as the "facts vs. views" rule in
[`OVERVIEW.md`](OVERVIEW.md) — synthesis is the views, and views are recomputable.

## Adding a new coherence check

```python
def my_check(...) -> CoherenceCheck:
    a = ...   # model A's read
    b = ...   # model B's read
    diff = abs(a - b)
    return CoherenceCheck(
        name="my_check",
        passes=(diff < threshold),
        metric=diff,
        commentary=f"|A − B| = {diff:.2f}; "
                   f"{'agree' if diff < threshold else 'disagree'}",
    )
```

Add to the list in `cross_model_coherence(...)`. Tests live in
`tests/test_synthesis.py`.

## Where to read next

- Notebooks: [`../notebooks/credit/06_recession_ensemble.ipynb`](../notebooks/credit/06_recession_ensemble.ipynb)
  shows the component-disagreement signal in action.
- **[`SERVICE.md`](SERVICE.md)** — synthesis surfaces over HTTP at the regime/coherence routes (Phase B).
