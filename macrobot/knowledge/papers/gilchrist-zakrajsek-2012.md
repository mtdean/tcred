# Credit Spreads and Business Cycle Fluctuations (Gilchrist & Zakrajšek, 2012)

**Citation:** Gilchrist, S. & Zakrajšek, E. (2012). "Credit Spreads and Business Cycle
Fluctuations." *American Economic Review*, 102(4), 1692–1720. (NBER WP 17021.)
**Link:** https://www.nber.org/papers/w17021
**Family:** credit
**Status:** reproduced (recession-risk side) — 12-month recession probit on EBP +
term-slope + real-FFR achieves **AUC 0.876** on 531 monthly obs (1973-02 → 2024-12),
matching GZ's reported AUC ~0.89. The bond-level EBP construction itself isn't
reproduced here (needs a corporate-bond micro panel); we consume the Fed's published
GZ/EBP series. Validation: `scripts/validate_ebp.py`.

## One-line contribution
Builds a clean corporate-bond credit-spread index from bond-level data and splits it into a
**default-risk** piece and a residual — the **Excess Bond Premium (EBP)** — and shows the EBP
predicts recessions and economic activity better than the spread itself.

## Model
### Step 1 — the GZ spread (bond level)
For each senior unsecured corporate bond `k`, build a *synthetic risk-free* bond with the
exact same promised cash flows, priced off the zero-coupon Treasury curve. The **credit
spread** is the bond's yield minus that synthetic Treasury's yield:

    s_{k,t} = y_{k,t} − y^{rf}_{k,t}

> *"the difference between the bond's yield-to-maturity implied by its daily price and the
> yield-to-maturity of a synthetic risk-free security that mimics exactly the cash flows of
> the corresponding corporate bond."*

Averaging across bonds gives the **GZ credit-spread index**.

### Step 2 — decompose into default risk + EBP
Regress each bond's log spread on a firm-level default-risk measure (a Merton
**distance-to-default**, `DD`) plus bond characteristics `Z` (duration, coupon, age, par,
ratings/issuer effects):

    ln s_{k,t} = β · DD_{i(k),t} + γ' Z_{k,t} + ε_{k,t}

The **predicted spread** is the default-risk component; the average residual across bonds is
the **Excess Bond Premium**:

    EBP_t = mean_k ( s_{k,t} − ŝ_{k,t} )

> *"decompose each bond's GZ spread into two components: one component is the expected
> default component, and the other component is the residual (related to the risk premium)."*

### Step 3 — predictive use
Use the EBP (and the GZ spread, Treasury-curve slope, real funds rate) in forecasting
regressions for activity and in a recession-probability **probit** at horizons up to a year.

> *"The predictive content of credit spreads is due primarily to movements in the excess
> bond premium … An increase in the excess bond premium appears to reflect a reduction in
> the risk-bearing capacity of the financial sector."*

## Key assumptions
- Distance-to-default adequately captures *firm-specific expected default risk*, so whatever
  is left in the spread (the EBP) is **not** about fundamentals but about credit-supply /
  risk appetite / intermediary balance-sheet capacity.
- Senior unsecured bonds with observable secondary-market prices are representative.
- The default-risk-to-spread mapping is stable enough to estimate over the panel.

## Data
- Secondary-market month-end prices/yields on senior unsecured US corporate bonds (the
  paper uses a large micro panel, ~1973–2010), merged with firm equity data for
  distance-to-default, plus the zero-coupon Treasury curve for the synthetic risk-free leg.
- For a lightweight reproduction we proxy with public aggregate OAS indices
  (`BAMLC0A0CM` IG, `BAMLH0A0HYM2` HY) and the published Fed EBP series as the benchmark.

## Results to reproduce
- EBP **rises ahead of NBER recessions** and adds predictive power for industrial
  production / employment beyond the raw spread.
- Recession-risk probit reproduces the qualitative lead documented in the Fed FEDS notes
  (https://www.federalreserve.gov/econres/notes/feds-notes/updating-the-recession-risk-and-the-excess-bond-premium-20161006.html).
- Reproduction metric: our constructed EBP correlates highly with the published Fed series
  over the overlapping window; probit AUC for 12-month-ahead recessions in a stated range.

## Reproduction notes
- True bond-level reproduction needs a corporate-bond micro panel (not fully public). The
  buildable public version: (a) take a public EBP/GZ series as ground truth, (b) reproduce
  the *recession-probit* and the *EBP-leads-activity* stylized facts, (c) optionally rebuild
  a simplified EBP from aggregate OAS minus a default-risk proxy.
- **Implements in:** `src/macrobot/models/credit/ebp.py` (`ExcessBondPremiumModel`).
- **Real-data reproduction (2026-05-29).** `scripts/validate_ebp.py` loads the
  Fed-published GZ/EBP series + FRED controls (10y-3m slope, real FFR, NBER recessions)
  and fits the 12-month recession probit on 1973-02 → 2024-12 (531 monthly obs).
  Result: **in-sample AUC 0.876** (target 0.85 ± 0.15; GZ's published figure is ~0.89).
  Coefficients have the expected signs and roughly the published magnitudes:
  EBP **+1.60** (positive → higher EBP raises recession risk),
  slope **−0.39** (negative → steeper curve lowers risk),
  real FFR **+0.05** (mildly positive — restrictive policy raises risk).
  Current (Apr-2026) EBP = −0.22pp, GZ spread = 0.92pp → fitted 12m recession
  probability ≈ **6.9%**.
- **Fix (2026-05-29):** `load_fed_ebp` now uses `requests` with a browser-style
  `User-Agent` when fetching from `federalreserve.gov`. `pd.read_csv(url)` goes
  through urllib's default UA, which the Fed returns HTTP 403 for.

## Relevance to credit / rates
This is arguably the single most decision-relevant macro-credit signal for a buy-side credit
desk: the EBP is a direct read on **credit-supply / risk appetite** that leads the cycle. It
separates "spreads are wide because defaults are coming" (fundamentals) from "spreads are
wide because intermediaries are pulling back" (a supply shock that itself causes downturns).

---

## Plain-English filing  *(bachelor's-econ readable)*

**The question it answers.** When corporate bond spreads widen, is it because companies are
genuinely more likely to default, or because investors have simply lost their appetite for
risk? This paper separates the two — and shows the *appetite* part is what warns of
recessions.

**Core assumptions (in words).**
- You can measure a firm's true default risk from its stock price and leverage (the "distance
  to default," a Merton-model idea).
- After you strip out that fair compensation for default risk, whatever spread is *left over*
  reflects investor risk appetite and how much capacity banks/funds have to bear risk — not
  fundamentals.
- Bonds with observable market prices represent the broader corporate credit market.

**Core modeling technique (in words).** (1) For every bond, compute its spread over a
made-up Treasury bond with identical cash flows — a clean apples-to-apples spread. (2) Run a
regression explaining those spreads with default risk and bond features; the *predicted*
part is "deserved" compensation for default, the *leftover average residual* is the **Excess
Bond Premium**. (3) Feed the EBP into recession-forecasting regressions.

**How to read the output.**
- *GZ spread:* a clean overall credit-spread gauge.
- *Default component:* how much of the spread is justified by genuine default risk.
- *Excess Bond Premium (EBP):* the "fear/appetite" residual. When it jumps, history says
  credit is being rationed and a downturn often follows — a leading red flag for a credit
  book, distinct from spreads simply tracking the economy.
