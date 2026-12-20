# International Business Cycles: World, Region, and Country-Specific Factors (Kose, Otrok & Whiteman, 2003)

**Citation:** Kose, M. A., Otrok, C., & Whiteman, C. H. (2003). "International Business Cycles: World, Region, and Country-Specific Factors." *American Economic Review*, 93(4), 1216–1239.
**Link:** https://doi.org/10.1257/000282803769206278 · abstract: https://www.aeaweb.org/articles?id=10.1257/000282803769206278 · full text used here (authors' final manuscript, archived from Whiteman's University of Iowa page on 2003-06-20): https://web.archive.org/web/20030620214646/http://www.biz.uiowa.edu:80/faculty/cwhiteman/KOWAER.pdf
**Family:** other (international business cycles; design basis for `models/credit/global_local_factors.py`)
**Status:** summarized

> **Source and page convention.** The AER PDF is paywalled. Every quote below comes from the
> authors' manuscript `KOWAER.pdf` (58 pages, archived June 2003; same title, same abstract
> wording as the AER abstract). Page numbers are that manuscript's own page numbers, **not**
> AER pages 1216–1239. Quotes are copied from the PDF text layer with line breaks joined. The
> only edit is removing spaces that the text extraction inserted inside words (e.g. "v ariation" →
> "variation"). Where a quote has had that fix, it is marked †.

## One-line contribution

KOW estimated a world business cycle on the whole world rather than on the G7. A Bayesian
dynamic factor model splits each country's output, consumption and investment growth into a
world factor, a regional factor, a country factor and an idiosyncratic part. The world factor
matters. The regional factor mostly does not: the apparent "European cycle" is really the world
cycle.

## Model

Observation equation (manuscript p. 5, eq. 1): for series *i* (one aggregate of country *n* in
region *r*),

    y_{i,t} = a_i + b_i^world f_t^world + b_i^region f_{r,t}^region + b_i^country f_{n,t}^country + ε_{i,t}

- Idiosyncratic errors: AR(p_i), normal, and uncorrelated across series. The factors are AR(q_k)
  with normal innovations (manuscript p. 6, eqs. 2–4). "Thus all comovement is mediated by the
  factors, which in turn all have autoregressive representations (of possibly different orders)."
  (p. 6)
- Size: N = 60 country factors, R = 7 regional factors, 1 world factor. The manuscript says
  "with over 1600 parameters and 68 dynamic factors" (p. 8).
- Variance decomposition (manuscript p. 14, eq. 6). With orthogonal factors,
  var(y_i) = (b^world)² var(f^world) + (b^region)² var(f^region) + (b^country)² var(f^country) + var(ε).
  The world share is (b^world)² var(f^world) / var(y_i), and
  > "These measures are calculated at each pass of the Markov chain; dispersion in their
  > posterior distributions reflects uncertainty regarding their magnitudes." (p. 14)

## Key assumptions

- **Identification (signs):**
  > "Signs are identified by requiring one of the factor loadings to be positive for each of the
  > factors. In particular, we require that the factor loading for the world factor be positive
  > for U.S. output" (p. 6)

  Scales are identified by fixing each factor-innovation variance to a constant (p. 6,
  following Sargent-Sims and Stock-Watson). This is our paraphrase, because the variance symbol
  does not extract cleanly.
- **Estimation:** Bayesian data augmentation with Gibbs sampling. The sampler draws
  parameters given factors, then the world factor, then the regional factors, then the country
  factors (p. 7):
  > "This sequential sampling of the full set of conditional distributions is known as “Gibbs
  > sampling.”" (p. 7)
- **Priors and lags:**
  > "In our implementation, the length of both the idiosyncratic and factor autoregressive
  > polynomials is 3. The prior on all the factor loading coefficients is N(0,1)." (p. 8) †

  The AR coefficients have prior N(0, diag(1, 0.5, 0.25)), which shrinks longer lags toward
  zero (p. 8; the matrix is our reading of the extracted layout).
- **Growth rates, so country size is irrelevant:**
  > "In the procedure used here we are working in growth rates, so the size of the country can
  > have no direct impact on the results." (p. 8)

## Data

- Penn World Tables 5.5. Real output, consumption and investment, **annual 1960–1990**. Only
  countries with PWT data-quality grade C- or better and complete data are kept (p. 8).
- Transform: "Each series was log first-differenced and demeaned" (p. 8) †.
- "Thus we used M=3 series per country for N=60 countries, with T = 30 time series observations
  for each." (p. 8)
- Seven regions: North America, Latin America, Europe, Africa, Developed Asia, Developing Asia,
  and Oceania (p. 5).

## Results to reproduce

**Headline variance shares** (manuscript Table 4, PDF p. 48: medians across countries of the
posterior-median share, in %, with the 1/3 and 2/3 posterior quantiles in brackets):

| | world | region | country | idiosyncratic |
|---|---|---|---|---|
| World median, output | **14.7** [13.2, 16.5] | 2.2 [0.9, 4.3] | 65.0 [60.8, 68.6] | 12.8 [10.7, 14.7] |
| World median, consumption | 8.6 [7.3, 10.0] | 2.3 | 49.8 | 27.1 |
| World median, investment | 7.3 [5.8, 8.6] | 1.9 | 35.0 | 46.7 |
| G7 median, output | **36.6** [33.9, 39.3] | 4.0 | 35.8 | 7.9 |
| G7 median, consumption | 36.0 | 3.5 | 20.2 | 35.9 |
| G7 median, investment | 18.7 | 3.6 | 42.1 | 15.2 |

(These are medians taken column by column, so a row does not sum to 100.)

In the text:

> "As Table 4 indicates, the world factor (the world business cycle) accounts for almost 15
> percent of aggregate variation in output growth, almost 9 percent of consumption growth
> variation, and 7 percent of investment growth volatility." (p. 16) †

> "while the world factor explains 37 percent of output growth volatility in the G7 economies,
> 15 percent of output growth variation in other countries is attributable to the world factor."
> (p. 16)

> "Upon decomposing the variance of each aggregate into the fractions attributable to each type
> of factor, we find that the world factor accounts for a larger fraction of business cycle
> variability in developed countries than in developing countries." (p. 3)

Regional factors are minor:

> "Sixth, our findings indicate that regional factors play a minor role in explaining
> macroeconomic variation: they explain less than 3 percent of output, consumption, and
> investment growth volatility in the median country (see table 4)." (p. 17)

> "while the European aggregates do display comovement, the source is not distinctly European,
> but rather, worldwide." (p. 18) †

Spread across countries: in Europe the world share of output growth runs "from a low of less
than 4 percent in Iceland to a high of 68 percent in France" (p. 15). For Japan, "the world
factor explains 38 percent of Japanese output growth volatility" (p. 16).

Persistence: "most of the persistent, or low frequency, comovement across economies is captured
by the world factor" (p. 14).

**Targets for our module (our interpretation, not KOW's):**

1. Qualitative: the world factor explains a non-trivial minority of variance, the country factor
   explains more, and the world share is larger for advanced economies.
2. Synthetic recovery test: simulate the KOW structure and recover the factors (already
   `tests/test_global_local_factors.py::test_recovers_world_and_country_factors`).

## Reproduction notes

- **Module:** `src/macrobot/models/credit/global_local_factors.py`. Its docstring names KOW as
  the design. Generated report: `docs/global_local_factors.md`. Runner:
  `scripts/run_global_local.py`.
- **What we copy from KOW:** the two-level structure y = a·G + b·L_c + e with orthogonal world and
  country factors of unit variance. We also copy the variance-share decomposition: the per-series
  shares of world, country and idiosyncratic variance, averaged per country, in the `shares`
  output.
- **What differs (our design choices):**
  - Estimation is ridge-penalised alternating least squares on an unbalanced panel, not KOW's
    Bayesian Gibbs sampler. It is deterministic and fast, but there are no posterior bands. KOW
    report 1/3 and 2/3 posterior quantiles.
  - There is **no regional level**. KOW's own result (the median regional share is below 3 %)
    supports dropping it.
  - The factors have **no AR dynamics**. KOW use AR(3) factors and AR(3) errors.
  - The data are **credit-cycle indicators**, not output, consumption and investment growth. They
    are quarterly z-scores from 1995, against KOW's annual growth rates for 1960–1990. Four blocks
    (household and corporate build-up and stress) are estimated separately.
  - Countries with fewer than 2 series in a block get no country factor.
- **Our numbers vs theirs.** Average world share across countries, from
  `docs/global_local_factors.md`, generated 2026-12-20:

  | block | world share |
  |---|---|
  | corporate build-up | 0.23 |
  | household build-up | 0.16 |
  | household stress | 0.14 |
  | corporate stress | 0.12 |

  That is the same order of magnitude as KOW's world-median output share (14.7 %). It is well
  below their G7 output share (36.6 %). Our statistic is a cross-country **mean** and KOW's is a
  **median**, so the comparison is indicative only.
- **Stylised-fact check:** the world stress factors peak in 2008–10. In 2009 the world household
  stress factor is +3.58 and the world corporate stress factor is +2.98. The check passes. It is
  our check, not a KOW result.
- **Citation bug found while writing this note:** the `PaperRef` in
  `global_local_factors.py` (line ~213) gives DOI `10.1257/000282803769206296`. The AEA and
  IDEAS pages give **`10.1257/000282803769206278`**. This note does not fix the code.

## Relevance to credit / rates

The credit-desk question is whether a country's credit stress is global (beta) or local (alpha).
KOW's decomposition answers it directly. A high world share means country selection adds little
and the macro call dominates. A low world share means local analysis matters. KOW's finding that
the world share is larger in advanced, stable economies suggests DM credit cycles co-move more
than EM ones.

---

## Plain-English filing

**Core assumptions (in words).** Each economic series in each country is the sum of a few
things: a worldwide tide that lifts or sinks all countries, a regional current, a tide specific
to that country, and leftover noise. None of these components is observed. They are inferred
from which series move together.

**Core modeling technique (in words).** A dynamic factor model estimated by Bayesian simulation.
The method repeatedly guesses the hidden factors, fits simple regressions given those guesses,
and re-guesses the factors given the regressions. Then it measures what fraction of each series'
ups and downs each factor accounts for.

**How to read the output.** "World share = 15 %" means about one-seventh of a typical country's
output-growth volatility is the common global cycle. For G7 economies it is more than a third.
Regional cycles barely register once the world cycle is accounted for. In macrobot, the same
reading applies to credit build-up and stress: a high world share is a global call, and a low
world share means look at the country.
