# Research scan: calibration literature, parameter tables, open code (agent report, 2026-11-20)

"Verified" = primary document opened (text extracts kept locally in `data/raw/reference/extracts/`, PDFs in `data/raw/reference/pdf/`); "secondary" = number from a citing document or snippet.

## 0. Default parameter sheet

| Parameter | Middle-market direct lending (MM) | BSL | Published range / anchor | Source |
|---|---|---|---|---|
| 1-yr TTC PD, single-B | 3.0–4.5% (payment defaults 2–4%; 5–9% incl. DEs / PIK amendments) | 2.93% (S&P global B 1981–2024) | S&P 1-yr: BB 0.56, B 2.93, CCC/C 26.12; stdev B 3.21, CCC/C 11.60; max B 13.84 | S&P 2024 Global study Tables 4/24 (verified) |
| 1-yr TTC PD, BB | 0.6–1.0% | 0.56% | | same |
| Cumulative PD B (Y1/3/5/7/10) | scale S&P B ×1.2–1.5 | 2.93 / 10.46 / 15.60 / 18.90 / 22.02 | BB 0.56/3.12/5.75/7.94/10.44; CCC/C 26.12/41.32/46.53/48.61/50.43; IG 0.08/0.37/0.77/1.17/1.69; SG 3.54/9.55/13.64/16.39/19.15 | S&P Table 24 (verified) |
| 1-yr migration matrix | S&P Table 21, NR redistributed, D column scaled up | S&P Table 21 as-is | below | S&P Table 21 (verified) |
| Asset correlation ρ | 0.10–0.15 (Basel SME at PD 3%, S=€20m → 0.12; Lopez <$300m 0.10–0.11) | 0.15–0.20 (Basel PD 1–3% → 0.19–0.15; Lopez US 0.1625) | default-rate estimates 0.5–2% (Düllmann-Koziol) to 14% (D-S); equity-based 20–35% (CreditMetrics) | CRE31, Lopez 2002/04, D-K 2013, D-S 2003 (all verified) |
| 1st-lien recovery mean | 60% (restructuring-implied 45–51c 2024–25; ultimate ~68–69%) → LGD 40% | 65–70% ultimate (Moody's TL 71% 1987–2023; LCD 75%; S&P 73%); trading 60% → LGD 30–35% HTM / 40% MTM | 1L trading recoveries 53–88% by year 1990–2023 | Moody's via BMA 2024 (verified), Moody's Dec-2023 (verified), KBRA DLD (verified) |
| Cov-lite haircut on 1L recovery | n/a (MM has maintenance covenants) | −9 to −11 pts (57 vs 66; LT 64 vs 75) | | Moody's Sep-2025, S&P Feb-2024 (secondary) |
| 2nd-lien recovery | 30–40% | 40–50% (LCD 52% 1987–2019; Fitch 41%; 2025 implied 37.5%) | | secondary |
| Senior unsecured bond recovery | 35–40% | 38% trading / 47% ultimate | | Moody's via BMA (verified) |
| LGD distribution | beta mean 0.40 sd 0.25, or 2-point mixture (p≈0.4 near-full recovery, else beta mean ~0.40) | beta mean 0.30–0.35 sd 0.25 | Moody's enterprise recovery beta on [0,120%] mean 50% sd 26%; Carty-Lieberman sr unsec 51.13 (sd 25.45) | Moody's LGD methodology 2006, CreditMetrics TD Table 2.2 (verified) |
| PD–LGD link | Frye-Jacobs k ≈ 0.3–0.5; or ABRS: RR = 0.509 − 2.61·DR | same | Frye 2000: at 10% DR recovery −25 pts; EBA downturn LGD = LT avg + 15 pp | Frye 2000, ABRS 2004/05, Frye 2013 (verified) |
| Workout duration | 9–18 months | 15 months avg in bankruptcy, half <12 | | Moody's URD 2007 (verified) |
| Revolver LEQ/CCF on undrawn | 50–60%, rising with time to default; ~75% IG-like, ~25% near default | 40–50% (Araten-Jacobs 43%, Jacobs 39%); Basel 40% | Asarnow-Marker ~60%; Spanish register 59.6% | FRBSF WP 2009-02, CRE32 (verified) |
| DDTL utilisation at default | 100% of commitment (conservative) or 75% within 12m of expiry | n/a | no published study | judgement |
| Annual prepayment | 10–20% (lore; MM loans run 3–4 yrs) | 15–30% (15.8% TTM Sep-2023 trough, 20.7% 2025) | peaks at price 99–100.5 | PitchBook LCD (secondary) |
| Severely adverse macro | Z shift reproducing unemployment +5.5 pp to 10%, BBB spread +4.7 pp to 5.7 pp | same | | Fed 2026 scenarios (verified) |
| Realised annual credit loss, MM | ~1.0% p.a. long run (CDLI since 2004; 0.75% TTM Q2-2025) | ~0.9–1.0% (1L default ~3% × LGD ~30%) | | Cliffwater (secondary) |

Judgement: for MM, agency TTC matrices and BSL recovery tables are usable only after scaling PD up and cutting 1L recovery 10–15 pts versus BSL ultimate averages; for BSL, S&P/Moody's tables are directly defensible.

## 1. PD term structure, migration, correlation

**S&P global one-year transition matrix, 1981–2024 (%), Table 21** (source PDF https://maalot.co.il/Publications/FTS20250331162126.pdf mirroring the 2025-03-27 study):

| From\To | AAA | AA | A | BBB | BB | B | CCC/C | D | NR |
|---|---|---|---|---|---|---|---|---|---|
| AAA | 87.28 | 8.92 | 0.51 | 0.03 | 0.10 | 0.03 | 0.05 | 0.00 | 3.08 |
| AA | 0.45 | 87.74 | 7.50 | 0.44 | 0.05 | 0.06 | 0.02 | 0.02 | 3.74 |
| A | 0.02 | 1.48 | 89.42 | 4.64 | 0.23 | 0.10 | 0.01 | 0.05 | 4.04 |
| BBB | 0.00 | 0.07 | 3.05 | 87.33 | 3.21 | 0.40 | 0.09 | 0.14 | 5.71 |
| BB | 0.01 | 0.02 | 0.10 | 4.44 | 78.89 | 6.25 | 0.50 | 0.56 | 9.23 |
| B | 0.00 | 0.02 | 0.06 | 0.14 | 4.47 | 75.18 | 4.79 | 2.93 | 12.41 |
| CCC/C | 0.00 | 0.00 | 0.07 | 0.13 | 0.40 | 13.18 | 45.07 | 26.12 | 15.03 |

Stdevs of D column: BB 0.76, B 2.87, CCC/C 11.29. Multi-year B→D: 10.60 (3y) / 16.37 (5y) / 20.23 (7y). Redistribute NR pro rata (CreditMetrics TD Table 6.2). Table 4 stdev of 1-yr default rates: BBB 0.24, BB 0.95, B 3.21, CCC/C 11.60 (back out implied single-factor ρ). 2024 global SG default 3.94%; US SG 5.1%. Time to default: CCC+ or lower 2.0 yrs, B 5.2 yrs, all SG 5.4 yrs (median 4).

**Basel IRB corporate correlation** (CRE31.5/31.7/31.8, https://www.bis.org/basel_framework/chapter/CRE/31.htm): R = 0.12·w + 0.24·(1−w), w = (1−e^{−50·PD})/(1−e^{−50}); SME adjustment −0.04·(1−(S−5)/45), S = sales €m (floor €5m). PD 1% → 0.193; 3% → 0.147; 3% & S=€20m → 0.120; S≤€5m → 0.107. 1.25× for large/unregulated financials.

**Empirical ρ**: Lopez (FRBSF WP 2002-05, https://www.frbsf.org/wp-content/uploads/wp02-05bk.pdf): US 0.1625; by assets US: ≤$20m 0.10, $20–100m 0.15, $100–300m 0.175, $300m–1bn 0.225, >$1bn 0.30; falls with PD (0.15 → 0.10). Düllmann-Scheule 2003: 0.012–0.14 by size/rating. Düllmann-Koziol 2013: 0.3–0.8% (turnover ≤€50m), 1.5–1.7% (>€50m), downward-biased. Moody's GCorr: RSQ on industry×country composite factor, private-firm RSQ lower and falling with size (values not public). CreditMetrics: 20–35% equity-based. Use default-rate estimates as lower bracket, Basel as upper.

**PIT/TTC**: cPD(Z) = Φ[(Φ⁻¹(PD) − √ρ·Z)/√(1−ρ)]; invert observed default rates for Z_t (Belkin-Suchower-Forest 1998), regress Z on macro for scenarios (GCorr Macro http://ma.moodys.com/rs/moodys/images/Applications_of_GCorr_Macro.pdf). Caveat: TTC PD is the cycle-average of cPD, not cPD at Z=0. Vasicek 2002 https://www.maths.univ-evry.fr/pages_perso/crepey/Credit/Vasicek.pdf ; Gordy 2003 https://www.federalreserve.gov/pubs/feds/2002/200255/200255pap.pdf .

**Ratio-based PD**: Altman Z'' = 6.56·WC/TA + 3.26·RE/TA + 6.72·EBIT/TA + 1.05·BE/TL (grey 1.10–2.60; +3.25 EM variant); Ohlson O-score; RiskCalc original (Falkenstein-Boral-Carty 2000, SSRN 236011). Use as rank-orderers mapped to a grade, calibrated to agency tables + MM uplift.

**MM vs BSL evidence 2024–26**: Fitch PMR default 9.2% 2025 (8.1% 2024, 3.6% 2023) vs 4.5% BSL; Fitch PCDR ~5.2%. Moody's (Oct-2026, https://www.moodys.com/web/en/us/site-assets/risk-assessments-within-private-credit.pdf): 607 CE issuers, 4.0% defaulted 12m to Jun-2026, 5.8% incl. PIK amendments; 17% use PIK; >60% of PIK issuers Caa1 or lower after ~3 yrs from B3. Moody's Analytics Jul-2025: US HY default 5.8% (2.1% ex-DE; 64% of H1-25 defaults were DEs); LL projected 7.5% end-2025 vs 3.4% historical avg. KBRA KMDM Q3-25 3.5% count / 2.1% notional; Q1-26 3.1%. Proskauer 1.84% Q3-25, 2.46% Q4-25, 2.73% Q1-26 (697 loans, $189bn). Lincoln covenant default 2.9% Q1-25, bad-PIK 6.4%, 11% PIK. arXiv 2603.14491: MM default 1.8–3.2% vs BSL 1.1–2.4% (2010–2023); MM 1L recovery ~69% vs BSL ~65%. Use the inclusive (DE/PIK-amendment) default definition and model LGD at restructuring.

## 2. LGD / severity
- Moody's long-run (via BMA Sep-2024 https://cdn.bma.bm/documents/2024-09-05-11-50-00-Private-Credit---Deep-dive-on-Direct-Loans-CLOs-and-Private-Placements.pdf): trading-price 1983–2023: 1L loan 65%, 1L bond 55%, sr unsec 38%. Ultimate 1987–2023: revolvers 87%, term loans 71%, sr secured bonds 62%, sr unsec 47%. Moody's Dec-2023 report: TTM US 1L loan $54.7 (n=93), 5-yr avg $60.1 (sd 5.1); sr unsec $26.2 TTM, 5-yr $37.9 (sd 10.6).
- Moody's URD 2007 summary: loans ultimate 82% mean / 100% median; bonds 37/24; family 52% sd 26; loan recoveries far less cyclical than bonds; 15 months in bankruptcy avg.
- Moody's LGD methodology 2006 (https://care-mendoza.nd.edu/assets/152347/loss-given-default-rating-methodology.pdf): enterprise value at resolution ~ beta on [0,120%] of liabilities, mean 50.21% sd 26.46%; loan-only structures enterprise LGD ~35% (mean recovery 64%, 13/42 at ≥100%).
- S&P/LCD LossStats 1987–2019: 1L TL 75%, 2L 52%, bonds 47%; S&P Dec-2023 long-term loan 73%, recent cohorts below trend. Cov-lite: S&P −11 pts avg (median gap 34), 2010–Sep-2023 cov-lite 61%; Moody's 57 vs 66 (2023–mid-2025), LT 64 vs 75.
- Private credit: KBRA DLD implied recovery at restructuring 51c (2024), 45c (2025); PIK loans 41.6 vs non-PIK 52.6 (2025) https://www.kbra.com/analytics/products/dld/insights/pik-loans-drag-implied-recoveries-kbra-dld-direct-lending-index ; Fitch 1L emergence 2025 43% debt-weighted; LCD price-implied 1L 48.8% 2025 (10-yr 48.6%), 2L 37.5%. NBER WP 34617 (Jan-2026): LGD "considerably higher" in private credit. Cliffwater realised loss ~1.0% p.a. since 2004.
- PD–LGD: Frye 2000 https://www.chicagofed.org/~/media/publications/risk-management-papers/sr-2000-8-pdf.pdf ; ABRS https://web-docs.stern.nyu.edu/salomon/docs/S-CDM-04-07.pdf : BRR = 0.509 − 2.610·BDR (R² 0.51), ln BRR = −1.983 − 0.293·ln BDR (R² 0.65) → RR at DR 2/5/10% = 45.7/37.9/24.8%; Frye-Jacobs cLGD(cDR) = Φ[Φ⁻¹(cDR) − k]/cDR, k = [Φ⁻¹(PD) − Φ⁻¹(EL)]/√(1−ρ), typical k 0.2–0.9 https://www.chicagofed.org/-/media/others/people/research-resources/frye-jon/frye-lgd-as-a-function-of-the-default-rate-091013-pdf.pdf . EBA downturn LGD fallback LT avg + 15 pp. Basel F-IRB LGD 40% sr unsec / 75% sub; A-IRB floors 25% unsec.
- Shape: bimodal (URD, Schuermann 2004); CreditMetrics TD Table 2.2 (Carty-Lieberman): sr secured 53.80/26.86, sr unsec 51.13/25.45, sr sub 38.52/23.81, sub 32.74/20.18, jr sub 17.09/10.90. For MM 1L use a two-component mixture.

## 3. EAD
- Asarnow-Marker 1995 LEQ ~60% declining with worse rating; Araten-Jacobs 2001 (408 facilities 1994–2000) avg LEQ ~43%, rising with horizon, falling with worse rating; Jacobs 2010 (496 defaulted revolvers 1985–2007) avg 39%, 33% at 1y → 48% at 4y, ~76% BBB → ~22% at D, utilisation strongest inverse driver; Jiménez-Lopez-Saurina 2009 (https://www.frbsf.org/wp-content/uploads/wp09-02bk.pdf) avg LEQ 59.6%, 48%+ one year pre-default, usage falls ~10%/yr of line age. Basel CCF 40% commitments, 10% unconditionally cancellable.
- DDTL: no draw-at-default study; availability ≤24m, ~1% ticking fee; treat undrawn within 12m of expiry as fully drawn in stress, else 50–75%.
- PIK: ~12.8% of BDC loans PIK-paying Q3-2025 (S&P); accrete EAD at coupon, LGD uplift ~10 pts.

## 4. Portfolio models and MC design
- CreditMetrics TD https://www.msci.com/resources/technical_documentation/CMTD1.pdf ; CreditRisk+ via Gordy 1998 https://www.federalreserve.gov/pubs/feds/1998/199847/199847pap.pdf ; Frey-McNeil 2003 (latent copula ≡ Bernoulli mixture; t-copula ν≈5–10 as stress variant) https://www.wu.ac.at/fileadmin/wu/d/i/statmath/Publications/Publications_Frey/Journal_Papers/frey-mcneil-JoR.pdf ; Glasserman-Li 2005 two-step IS (shift systematic mean, twist conditional PDs) for 99.9% tails.
- Moody's RiskFrontier/GCorr overview https://www.moodys.com/web/en/us/insights/resources/overview-of-modeling-credit-portfolios.pdf ; GCorr Macro conditions factors on CCAR scenarios; Fed 2026 severely adverse https://www.federalreserve.gov/publications/files/2026-final-supervisory-stress-test-scenarios-20260204.pdf (U +5.5 pp to 10%, BBB +4.7 pp to 5.7 pp with 72% in first quarter, CRE −39%, VIX 72).
- Recipe (floating-rate, callable): per quarter draw Z_t (AR(1) or macro-conditioned), industry factors, idiosyncratic; migrate via S&P generator with Z-shifted thresholds; default ⇒ EAD = drawn + LEQ×undrawn (+PIK), LGD from Frye-Jacobs-conditioned beta/mixture, recovery after 12–15m discounted at effective rate; survivors earn SOFR + spread + fees, revalued off rating-indexed spread curve (MTM) or carried at par (HTM); prepay hazard = base (15–30% BSL, lower MM) × f(price above par, call window), par + premium; return = carry + price change + prepay gains − default loss. Report HTM loss and MTM return distributions; IS for tails; ASRF analytic as benchmark.

## 5. Open-source code
| Package | Lang | Licence | What | URL |
|---|---|---|---|---|
| transitionMatrix | Python | Apache-2.0 | cohort/duration estimation, generators, thresholds; bundles S&P 2017 and JLT matrices | https://github.com/open-risk/transitionMatrix |
| correlationMatrix | Python | Apache-2.0 | correlation/factor structures (alpha) | https://github.com/open-risk/correlationMatrix |
| openLGD | Python | Apache-2.0 | LGD estimation (early) | https://github.com/open-risk/openLGD |
| portfolioAnalytics / creditPortfolioAnalytics | Python | Apache-2.0 | Vasicek/ASRF analytic loss distributions | https://github.com/open-risk/portfolioAnalytics |
| GCPM, crp.CSFP, CreditMetrics, AssetCorr | R | GPL / CRAN | CreditRisk+ / CreditMetrics MC with risk contributions; ρ estimators from default-rate series | CRAN |
| QuantLib experimental/credit | C++/Python | BSD | Gaussian/t latent models, random default, recursive/saddle-point loss | quantlib |
No `creditriskplus` on PyPI; Python CreditRisk+ options are thin — a 100-line Panjer implementation is the practical route.

## Gaps
No public source for Moody's private-firm RSQ, DDTL draw-at-default, or MM prepayment speeds (judgement defaults flagged). S&P/Morningstar pages 403 to scripts; S&P numbers from the mirrored PDF (verified).
