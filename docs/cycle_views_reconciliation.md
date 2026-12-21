# Reconciling the two credit-cycle views (2026-12-20)

TCRED's Global tab and macrobot both labelled countries with a "cycle phase", and they disagreed
(Japan "late cycle" in TCRED, expansion / recovery in macrobot; France "recovery" in TCRED,
downturn / repair in macrobot). This note records why, what was decided, and what changed.

## The two methods

| | TCRED `backend/data/global_macro.py` | macrobot `models/credit/global_credit_cycle.py` |
|---|---|---|
| Coverage | 21 economies | 47 economies |
| "Phase" input | BIS credit-to-GDP gap only: level (above / below 0) × 4-quarter direction | realised stress S (NPL changes, bankruptcies, unemployment changes, bank lending standards) and build-up B (LP loss pressure: credit gap, 3-year credit / GDP changes, real house prices, weighted by their estimated effect on losses) |
| Rule | gap ≥ 0 rising "late", gap ≥ 0 falling "downturn", gap < 0 rising "recovery", gap < 0 falling "deleveraging" | S ≥ 0.5 rising downturn, S ≥ 0.5 falling repair; otherwise B ≥ 0.75 late-cycle, 0 ≤ B < 0.75 expansion, B < 0 recovery |
| Separate cycles | one per country | corporate and household |
| Evidence | BIS early-warning literature (the gap signals 3-5 years ahead) | LP build-up predicts crises better than equal weights (AUC 0.73-0.76 vs 0.57-0.66); phases checked against 2007-09 US / Spain and the 2010-13 euro-area corporate downturn |

The underlying data agree (both read the BIS gap: Japan +5.0 pp in both). The disagreement is
method and vocabulary:

1. **Stress.** The gap quadrant cannot see realised stress, so TCRED called France, Italy,
   Australia "recovery" and Brazil "late" while their NPLs, bankruptcies or unemployment were
   rising. TCRED's "downturn" meant a falling positive gap, not losses.
2. **Labels.** TCRED "late" = any positive and rising gap; macrobot's late-cycle needs build-up
   ≥ 0.75 on the loss-weighted score (Japan 0.17 corporate, India 0.58-0.72: expansion). TCRED
   "deleveraging" and macrobot "recovery" both mean below-trend credit (Germany, Mexico).
3. **Build-up itself agrees** in 17 of 18 overlapping economies (sign of the gap vs sign of B);
   the exception is Australia.

## Decision

- **macrobot's phase is the cycle phase everywhere** (stress-aware, both sectors, wider
  coverage, better crisis evidence).
- **TCRED's gap quadrant stays as what it is:** the "credit-gap clock", labelled by what it
  measures ("above trend ↑", "below trend ↓"…), never as a phase.
- Where macrobot has no coverage (Singapore, Peru, Argentina) the heatmap shows the gap
  quadrant in italics, marked "gap".

## What changed

- TCRED backend `global_macro.get_global_overview`: each country's `cycle` gains `macrobot`
  (corporate, household, watch, note, as_of) read from the macrobot bundle
  (`tcred_views.json` → `cycle_triggers.countries`); `cycle.phase` keeps the gap quadrant
  (keys unchanged for compatibility). Tests: `backend/tests/test_global_macro.py`.
- TCRED frontend: the heatmap's phase column shows macrobot's C / H phases (tooltip: macrobot
  note + gap quadrant); the "Credit-Cycle Clock" is now the "Credit-Gap Clock" with quadrant
  labels "above / below trend ↑ / ↓"; the country detail header shows both.
- macrobot: nothing in the models changed; this note and `docs/cycle_triggers.md` explain the
  phase and its triggers.

## Country by country (snapshot 2026-12-20)

| economy | TCRED gap quadrant (gap) | macrobot corporate | macrobot household | why they differed |
|---|---|---|---|---|
| US United States | below trend ↑ (-9.4 pp) | repair | recovery | realised stress the gap cannot see (corp stress +0.61) |
| CA Canada | below trend ↑ (-15.8 pp) | recovery | recovery | agree |
| XM Euro area | below trend ↑ (-15.7 pp) | recovery | recovery | agree |
| DE Germany | below trend ↓ (-3.6 pp) | recovery | recovery | same reading: below-trend credit (different label) |
| FR France | below trend ↑ (-12.7 pp) | downturn | repair | realised stress the gap cannot see (corp stress +0.68, hh stress +1.03) |
| IT Italy | below trend ↑ (-12.1 pp) | recovery | downturn | realised stress the gap cannot see (hh stress +0.55) |
| ES Spain | below trend ↑ (-22.5 pp) | recovery | recovery | agree |
| GB United Kingdom | below trend ↑ (-16.2 pp) | recovery | recovery | agree |
| JP Japan | above trend ↑ (+5.0 pp) | expansion | recovery | gap above trend, but LP-weighted build-up below the late-cycle line (0.75) |
| CN China | below trend ↓ (-7.7 pp) | repair | repair | realised stress the gap cannot see (corp stress +0.53, hh stress +0.53) |
| KR Korea | below trend ↓ (-22.6 pp) | repair | recovery | realised stress the gap cannot see (corp stress +1.15) |
| AU Australia | below trend ↑ (-6.8 pp) | expansion | downturn | realised household stress (+0.81); and build-up positive from house prices and household credit while the gap is below trend (the one build-up disagreement) |
| IN India | above trend ↑ (+4.2 pp) | expansion | expansion | gap above trend, but LP-weighted build-up below the late-cycle line (0.75) |
| HK Hong Kong | below trend ↑ (-38.9 pp) | recovery | recovery | agree |
| SG Singapore | below trend ↑ (-21.1 pp) | — | — | not covered by macrobot (gap quadrant only) |
| BR Brazil | above trend ↑ (+0.6 pp) | repair | repair | realised stress the gap cannot see (corp stress +1.46, hh stress +1.46) |
| MX Mexico | below trend ↓ (-3.3 pp) | — | recovery | same reading: below-trend credit (different label) |
| CL Chile | below trend ↓ (-22.5 pp) | — | downturn | realised stress the gap cannot see (hh stress +0.54) |
| CO Colombia | below trend ↑ (-7.6 pp) | — | recovery | agree |
| PE Peru | — | — | — | no BIS gap and no macrobot coverage |
| AR Argentina | above trend ↑ (+3.6 pp) | — | — | not covered by macrobot (gap quadrant only) |
