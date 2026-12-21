# When Credit Bites Back (Jordà, Schularick & Taylor, 2013)

**Citation:** Jordà, Ò., Schularick, M., & Taylor, A. M. (2013). "When Credit Bites Back." *Journal of Money, Credit and Banking*, 45(s2), 3–28 (page range not verified for this note). (Drafts: NBER Working Paper 17621, November 2011; FRBSF Working Paper 2011-27, "When Credit Bites Back: Leverage, Business Cycles, and Crises", revised October 2012.)
**Link:** https://doi.org/10.1111/jmcb.12069 (DOI and NBER draft date not verified in this session) · NBER WP: https://www.nber.org/papers/w17621 · full text read for this note: https://www.frbsf.org/wp-content/uploads/wp11-27bk.pdf
**Family:** credit
**Status:** summarized. Our implementation is only loosely inspired by it: the boom hinge in `models/credit/panel_local_projections.py` (`core_boom` quarterly spec and `jst_lp` spec `boom`). The paper's recession-event design is not reproduced.

> **Source caveat.** NBER refused scripted downloads (HTTP 403), so all quotes and numbers come
> from the FRBSF Working Paper 2011-27 (October 2012 revision; same paper as NBER WP 17621).
> The JMCB version may differ in wording, tables and pagination, and the DOI above is the
> published article. Page numbers are the WP's printed numbers (PDF page = printed + 2). The
> "ﬁ"/"ﬂ" ligature glyphs are kept as extracted from the PDF.

## One-line contribution

Across more than 200 recessions in 14 advanced economies (1870–2008), recessions with a
financial crisis are deeper than normal recessions. Within both kinds, the faster leverage grew
in the preceding expansion ("excess credit"), the deeper the recession and the slower the
recovery: credit "bites back".

> "we document two key facts of the modern business cycle: ﬁnancial-crisis recessions are more
> costly than normal recessions in terms of lost output; and for both types of recession, more
> credit-intensive expansions tend to be followed by deeper recessions and slower recoveries."
> (Abstract, unnumbered p.; https://www.frbsf.org/wp-content/uploads/wp11-27bk.pdf)

## Model

**Unit of observation:** a business-cycle peak *t(r)* (the *r*-th recession), dated with the
Bry-Boschan algorithm on real GDP per capita. The paper has R = 223 peaks: 173 normal and 50
financial (p. 14).

**Treatment, "excess credit" ξ.** This is the trough-to-peak rate of change of bank loans/GDP in
the preceding expansion, in percentage points per year (ppy), measured relative to its mean:

> "We construct a measure of the “excess credit” of the previous boom—the rate of change of
> aggregate bank credit (domestic bank loans to the nonﬁnancial sector) relative to GDP , relative
> to its mean, from previous trough to peak" (p. 5)

> "For each peak date, a key pre-determined independent “treatment” variable will be the
> percentage point excess rate of change per year in aggregate bank loans relative to GDP in the
> prior expansion phase (previous trough to peak, where excess is determined relative to the
> mean). We denote this measure ξ and think of it as the “excess credit” intensity of the boom"
> (p. 14)

**Local projection (Jordà 2005) on the recession events, eq. (5), p. 25.** Our transcription,
since PDF extraction flattens the sub- and superscripts:

    Δ_h y^k_{i,t(r)+h} = α^k_i + θ^k_N N + θ^k_F F
                         + β^k_{h,N} N (ξ_{t(r)} − ξ̄_N) + β^k_{h,F} F (ξ_{t(r)} − ξ̄_F)
                         + Σ_{j=0..p} Γ^k_j Y_{i,t(r)−j} + u^k_{i,t(r)},   h = 1..5

Here N and F are normal and financial recession indicators, which sum to one, so there is no
constant. α_i are country fixed effects. Y holds the 7 control variables. The β coefficients are
the cumulated marginal effect of +1 ppy of excess credit within each bin:

> "Notice that the continuous treatment variable ξ enters in deviation from its mean in
> normal/ﬁnancial recessions respectively." (p. 25)

Controls Y (p. 26): growth of real GDP per capita, growth of real loans per capita, CPI
inflation, short rate, long rate, investment/GDP, and current account/GDP.

> "The controls are contemporaneous and 1-year lagged values of Y at horizon h = 0" (p. 29)

> "Notice that including ( 2), the growth rate of real loans per capita, and its lags, as controls
> will considerably stack the odds against ﬁnding that the credit build up during the boom
> matters in explaining the path of the recession and subsequent recovery." (p. 26)

The paper first estimates *unconditional* paths without Y (eq. 1, Tables 4–6), then the LP
*conditional* paths (Tables 7–8).

## Key assumptions

- **Predictive, not causal:**
  > "Our results should not be interpreted in a causal sense. We do not have exogenous sources of
  > variation in credit formation." (p. 23)
- **Only recession windows are used.** Data outside recessions is excluded: "the analysis is
  based on the subsample of recessions and what happens in their neighborhood. It does not use
  data outside those periods." (p. 23)
- **Crisis classification** follows Jordà-Schularick-Taylor (2011) for 1870–1960 and Laeven &
  Valencia (2008) "systemic" banking crises after 1960 (p. 6).
- **War windows excluded:** "the war windows 1914–18 and 1939–45 are excluded, as are data
  corresponding to peaks which are within 5 years of the wars looking forwards, or 2 years looking
  backwards" (p. 14, Table 3 notes).
- ξ is demeaned **within each bin**, because mean excess credit is higher before financial
  recessions.

## Data

- Annual, 1870–2008, 14 countries: "the United States, Canada, Australia, Denmark, France,
  Germany, Italy, Japan, the Netherlands, Norway, Spain, Sweden, Switzerland, and the United
  Kingdom" (p. 6). The data come from the Schularick-Taylor (2012) dataset, the precursor of JST.
- Real GDP per capita comes from Barro-Ursúa (2008). In JST R6 this is `rgdpbarro`, which our
  `jst_lp` also uses. Credit is domestic bank loans to the non-financial private sector (JST
  `tloans`).
- ξ summary statistics (Table 3, p. 14):
  - All recessions: mean **0.47 ppy** (s.d. 2.17), 154 observations.
  - Financial: mean **1.26** (s.d. 2.51), 35 observations.
  - Normal: mean **0.24** (s.d. 2.01), 119 observations.

## Results to reproduce

1. **Financial recessions are worse.** Unconditional result (Table 4, p. 16):
   > "The difference is about −3% in year 2,−4.4% in year 3,−4.1% in year 4 and−3.5% in year 5."
   > (p. 16)
   Summary from p. 5: "we ﬁnd that after 5 years the ﬁnancial recession path of real GDP per
   capita is about 4% lower than the normal recession path."
2. **LP conditional paths without ξ** (Table 7a, p. 27; 132 recessions, 101 normal and 31
   financial). Log real GDP per capita relative to the peak ×100, years 1–5:
   - Normal: −1.5, 0.0, 2.6, 3.1, 4.0
   - Financial: −3.0, −4.6, −3.9, −3.4, −2.0

   Excluding the Great Depression (Table 7b), the financial path ends at +0.9 in year 5.
3. **Main result: the extra loss from excess credit** (Table 8, p. 28; 121 recessions, 92 normal
   and 29 financial). Coefficients are per +1 ppy of ξ, in % of GDP per capita, years 1–5:
   - N×(ξ−ξ̄_N): −0.3, **−0.7\***, −0.8+, −0.9+, −0.7
   - F×(ξ−ξ̄_F): −0.4+, **−1.0\***, −0.4, −1.3+, −0.9

   Average treatments in the same table:
   - Normal: −1.3, 0.7, 3.2, 3.8, 4.8
   - Financial: −2.8, −4.1, −3.6, −2.8, −1.4

   > "the average coefﬁcient for normal recessions across the ﬁve horizon years is −0.51%; in the
   > case of ﬁnancial recessions the average coefﬁcient is half again as large, −0.76%." (p. 29)

   > "these coefﬁcients imply that a 1 s.d. change in the excess credit variable in each bin would
   > depress output in each bin by nontrivial amounts: the 5-year post-peak recovery path would be
   > lower on average by 1% in normal recessions and by 1.9% in ﬁnancial recessions." (p. 29)

   > "The paths are signiﬁcantly worse when excess credit is raised by 1 s.d.; the normal path is
   > dragged down by about 100 bps, and the ﬁnancial crisis path by about 200 bps." (p. 31)

   Equality of the N and F interaction coefficients is not rejected at any horizon (p-values
   0.47–0.82, Table 8).
4. **Other variables** (p. 31): investment falls about 5% in normal recessions and
   about 20% in financial ones, and a +1 s.d. ξ drags it down a further 3–4 pp. After high-ξ
   financial recessions, inflation is held near zero.

**Internal inconsistencies in the WP draft. Use the table values and flag them.**
- The p. 29 text gives average-treatment paths (−1.5 … +4.4 normal; −3.0, −4, −3.4, −2.7, −1.4
  financial) that do not match Table 8 (−1.3 … 4.8; −2.8 … −1.4).
- The text's joint test, "F(10,585) = 2.186; p = 0.017", differs from Table 8's "LM test: All
  excess credit coefﬁcients equal zero: F(10,585) = 3.026; p = 0.001".
- Averaging the Table 8 interaction rows gives about −0.68 (N) and −0.80 (F), not −0.51 / −0.76.
- The text was probably written for an earlier table vintage. Check the JMCB version.

**Relation to macrobot results (ours, not the paper's).** From `docs/panel_local_projections.md`,
`jst_lp`, 18 economies, 1950–2020, coefficients per 1 SD:

| our estimate | h = 1 | h = 3 | h = 5 | paper analogue |
|---|---|---|---|---|
| real GDP p.c., household loans/GDP 3y chg (`base`) | −0.21 (t −1.2) | **−1.26** (−3.7) | **−2.49** (−3.5) | sign matches the β's (more credit → lower path) |
| real GDP p.c., business loans/GDP 3y chg (`base`) | −0.56 (−1.8) | −1.19 (−2.1) | −1.31 (−1.4) | same sign |
| real GDP p.c., hinge above +1 SD (`boom`) | +0.24 (0.7) | −0.15 (−0.2) | −1.47 (−1.5) | convexity: the paper does not test it directly |
| unemployment, hinge (`boom`) | **−0.53** (−3.2) | −0.32 | +0.32 | — |

Quarterly `core_boom`: the unemployment hinge is +1.21 pp at h = 12 (t 1.8). The NPL hinge is
negative at −2.37 (t −2.9), likely because the NPL series start late.

Our household effect at h = 5, about −2.5% per SD, is the same order as the paper's 1 s.d.
excess-credit effect in financial recessions (−1.9%). The designs differ (see below), so this is
a sign and order-of-magnitude check only.

**Proposed reproduction target** (not implemented). An event-LP on JST R6:
- Date peaks with Bry-Boschan on `rgdpbarro`, flag F if `crisisJST` falls within the window, and
  compute ξ as the trough-to-peak demeaned ppy change in `tloans/gdp`.
- Targets:
  - (i) The F path is below the N path at h = 2..5 by 3–4.5 pp, with tolerance ±1.5 pp.
  - (ii) The F×ξ coefficients are negative on average across h = 1..5, in the range −0.4 to −1.3
    per ppy.
  - (iii) The 1 s.d. ξ effect averaged over h = 1..5 is about −1% (N) and −2% (F), with tolerance
    ±1 pp.

## Reproduction notes

- **What macrobot implements:** `src/macrobot/models/credit/panel_local_projections.py`.
  - Quarterly specs `core` / `core_dsr` / `core_boom` cover 37–38 countries and use
    Driscoll-Kraay SEs.
  - `jst_lp(jst_raw, horizons=5, lags=2, start=1950)` runs annual LPs on JST.
  - The "boom hinge" `max(household credit build-up − 1 SD, 0)` is *our* way of letting the
    household-credit effect steepen in large booms. JST 2013 motivated it, but the paper does
    not contain it.
- **How the designs differ:**
  1. The paper conditions on recession peaks (event sample, n ≈ 121–223). We use every
     country-period, so our coefficients mix expansions and recessions.
  2. The paper's treatment is ξ, measured trough-to-peak over the whole expansion, in ppy and
     demeaned within N/F bins. Ours are fixed 3-year (12-quarter) changes in loans/GDP,
     standardised, plus the hinge.
  3. The paper splits normal from financial recessions. We have no crisis interaction in the LP.
     Crisis probability lives separately in `crisis_logit`.
  4. Controls: the paper uses levels and lags of 7 macro variables at the peak. We use lags of
     the outcome's change plus country FE.
  5. Inference: the paper reports conventional SEs with country FE. We use Driscoll-Kraay.
- **Docstring fix:** `panel_local_projections.py` paraphrases the paper as "recessions preceded
  by credit booms are deeper". The verbatim abstract text is available (see "One-line
  contribution"). The quantitative anchor is p. 29: "the 5-year post-peak recovery path would be
  lower on average by 1% in normal recessions and by 1.9% in ﬁnancial recessions."

## Relevance to credit / rates

For a credit book, this paper sizes the loss given a downturn, not its probability. The same
recession is materially worse, with lower output, a collapse in investment and near-zero
inflation, when it follows a leverage boom. That is what our LP loss-pressure numbers translate
into NPLs, unemployment and bankruptcies. It pairs naturally with Schularick-Taylor (2012):
credit growth raises the *odds* of a crisis, and, per this paper, it also deepens *whatever*
recession follows, even a normal one. Recovery is slower after credit booms, which argues for
longer default cycles and wider recovery-adjusted spreads following leveraged expansions.

---

## Plain-English filing

**Core assumptions.** Compare every recession in 14 rich countries since 1870. Ask how fast
borrowing (bank loans relative to GDP) grew during the boom before it, and whether the recession
came with a banking crisis.

**Core technique.** Local projections: for each recession, regress the change in GDP per capita
1, 2, … 5 years after the peak on (a) whether it was a crisis recession and (b) how much faster
than usual credit grew in the preceding boom. Control for the state of the economy at the peak.

**How to read it.** A crisis recession leaves output about 4% lower after five years than a
normal one. On top of that, every extra percentage point per year of credit growth during the
boom makes the path roughly 0.5–1% lower. A typical "big boom" (one standard deviation, about
2–2.5 points per year) costs about 1% in a normal recession and about 2% in a crisis recession.
Debt built up in good times is paid for in bad times.
