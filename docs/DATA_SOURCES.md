# DATA SOURCES

All sources are public. The FRED API key lives in the `FRED_API_KEY` environment
variable — never commit it. Raw pulls cache to `data/cache/` (git-ignored).

## FRED / ALFRED (primary hub)
- **Access:** REST API, key required. ALFRED endpoint gives real-time *vintages*.
- **Use for:** most macro series + as a convenient mirror for Treasury/BLS/BEA series.
- **Key series (illustrative):**
  - Rates: `DGS3MO`, `DGS2`, `DGS10`, `DGS30`, `T10Y2Y`, `T10Y3M`, `FEDFUNDS`, `SOFR`
  - Term premium inputs / fed funds expectations: `EFFR`
  - Activity: `GDPC1`, `INDPRO`, `PAYEMS`, `UNRATE`, `ICSA`
  - Inflation: `CPIAUCSL`, `CPILFESL`, `PCEPI`, `PCEPILFE`, `T5YIE`, `T10YIE`
  - Credit: `BAMLC0A0CM` (IG OAS), `BAMLH0A0HYM2` (HY OAS), `BAA10Y`, `DRSFRMACBS`
- **Vintage:** prefer ALFRED vintages for any backtest/real-time evaluation.

## U.S. Treasury
- **Access:** Treasury "Daily Treasury Par Yield Curve Rates" (XML/CSV, no key).
- **Use for:** authoritative daily par yields; zero curve construction inputs for the
  term-structure models. Cross-check vs. FRED `DGS*`.

## BLS (Bureau of Labor Statistics)
- **Access:** BLS Public Data API (optional registration key raises rate limits).
- **Use for:** employment (CES/CPS), CPI detail, wages (`CES0500000003`), JOLTS.

## BEA (Bureau of Economic Analysis)
- **Access:** BEA API (free key).
- **Use for:** GDP & components, PCE, national/regional accounts at source granularity.

## FRED-MD / FRED-QD (McCracken & Ng)
- **Access:** monthly/quarterly CSV vintages published by the St. Louis Fed.
- **Use for:** standardized large macro panels (≈120+ monthly series) with documented
  stationarity transforms — the natural input to dynamic-factor / nowcasting models.
- **Citation:** McCracken, M.W. & Ng, S. (2016), "FRED-MD: A Monthly Database for
  Macroeconomic Research," *Journal of Business & Economic Statistics*.

## Reference series for reproduction targets
- **ACM term premium:** NY Fed publishes daily ACM term-premium estimates (1–10y) —
  used as the reproduction benchmark for the Phase-1 term-structure model.
- **Excess Bond Premium:** Fed FEDS-notes EBP / recession-risk series — benchmark for
  the Phase-2 credit model.

## Conventions
- Every loader returns the same `Series` / `Panel` containers (see `data/base.py`).
- Frequency alignment and transforms are centralized in `data/transforms.py`.
- Each stored forecast records the **data vintage** it was produced from.
