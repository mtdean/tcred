# Data dictionary (generated 2026-12-20 by `corpcredit data-dictionary`)

What each source puts in each canonical table: fill rates, codes, `extra` JSON keys, examples. Regenerate after loads — do not edit by hand.
Acquisition details (URLs, gotchas, caveats, results) are in `docs/sources.md`; column definitions in `src/corpcredit/schema.py`.

## Contents

- [loans](#loans) — sba (1,895,343), cdfi (1,590,003), bdc (373,559), nport (348,296), edgar_debt (253,152), exim (53,062), ssbci (30,178), edgar_revolvers (3,275), mslp (1,831), etf_holdings (1,126)
- [loan_observations](#loan_observations) — nport (1,923,695), edgar_debt (1,202,472), bdc (800,270), edgar_revolvers (20,455), etf_holdings (2,760)
- [credit_events](#credit_events) — sba (1,535,819), ct_ucc (418,791), cdfi (383,486), fjc_bankruptcy (234,119), courtlistener_bk (183,767), warn (52,386), edgar_events (6,159), edgar_plans (5,342), edgar_petition (540), ssbci (212), courtlistener_cases (109), mslp_match (64)
- [ratings](#ratings) — rating_history (880,831)
- [bank_quarter](#bank_quarter) — fdic (18,625,758)
- [reference_tables](#reference_tables) — nrsro_ex1 (25,273), dfast (5,353), census_bds (190), refs (155), corpcredit_fit (126), rating_history (44), edgar_plans (14), mslp (13)
- [entities](#entities) — edgar_sic (13,545)
- [borrower_financials](#borrower_financials) — edgar_fundamentals (129,176)
- [covenants](#covenants) — edgar_covenants (9,871)
- [macro_series](#macro_series) — fred (120,512), census_bds (15,940), bdc (2,250), dfast (2,080), fjc_bankruptcy (1,125), warn (926), snc (370)

## loans

One row per facility / holding / loan per source (static terms: borrower, industry, facility type, lien, amount, spread, dates). `loan_id` is source-native; `loan_key` is the best cross-source key (LoanX / CUSIP / ISIN, else a hash).

### loans · `sba` — 1,895,343 rows

*SBA 7(a) + 504 FOIA loan tapes (loan-level, charge-offs with amounts, 1991+)* · segment `small_business` · grain `loan` · cadence: quarterly · history: FY1991

<details><summary>Source notes (module docstring)</summary>

```
SBA 7(a) and 504 FOIA loan tapes — the only free loan-level US commercial credit dataset with realised losses.

https://data.sba.gov/dataset/7a-504-foia : six CSVs (7(a) by approval-FY block, 504 in two blocks), ~2.1M loans
FY1991 to date, refreshed quarterly with a new `asof_YYMMDD` suffix. Fields include gross approval, SBA guaranteed
share, approval and first-disbursement dates, initial rate (fixed/variable), term, NAICS, borrower state/county,
lender, business age/type, LoanStatus (PIF, CHGOFF, CANCLD, EXEMPT = open, COMMIT), PaidInFullDate,
ChargeOffDate, GrossChargeOffAmount, RevolverStatus.

We emit `loans` (funded loans only: status PIF / CHGOFF / EXEMPT) and `credit_events` (charge_off with loss amount
and date; payoff with date). Charge-off is SBA's post-liquidation figure, i.e. close to net loss on the whole
loan (guaranteed + unguaranteed), so recovery_rate = 1 - GrossChargeOffAmount / GrossApproval is a lower bound
on the true LGD-basis recovery (balance at default < approval). Open loans carry no delinquency state: the right
framing downstream is competing risks (PIF vs CHGOFF vs censored).
```

</details>

Dates: `origination_date` 1990-10-01 → 2026-09-30; `maturity_date` 1990-11-17 → 2056-08-11

| column | filled | example |
|---|---|---|
| `loan_id` | 100 % | sba:c24cf5e03aaf14c5 |
| `loan_key` | 100 % | sba:c24cf5e03aaf14c5 |
| `grain` | 100 % | sba_loan |
| `borrower_key` | 100 % | jackbinghamphotography |
| `borrower_name` | 100 % | JACK BINGHAM PHOTOGRAPHY |
| `industry_code` | 90 % | 541921 |
| `industry_scheme` | 100 % | naics |
| `industry` | 90 % | Photography Studios, Portrait |
| `country` | 100 % | US |
| `state` | 100 % | NH |
| `facility_type` | 100 % | term_loan |
| `lien` | 100 % | first |
| `currency` | 100 % | USD |
| `original_amount` | 100 % | 65000.0 |
| `reference_rate` | 100 % | PRIME |
| `coupon_fixed` | 8 % | 9.13 |
| `origination_date` | 100 % | 1990-10-01 00:00:00 |
| `maturity_date` | 100 % | 2010-10-01 00:00:00 |
| `lender` | 100 % | Granite State Economic Development Corporation |

Never filled: `borrower_id`, `sponsor`, `spread_bps`, `floor_bps`, `pik_rate`, `rating_orig`, `covenant_lite`

`grain`: sba_loan (1,895,343)
`industry_scheme`: naics (1,895,343)
`facility_type`: term_loan (1,895,343)
`lien`: first (1,895,343)
`currency`: USD (1,895,343)
`reference_rate`: PRIME (1,734,537), fixed (160,806)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `Program` | 100 % |  7A |
| `ProcessingMethod` | 100 % | Preferred Lenders Program |
| `JobsSupported` | 100 % | 0.0 |
| `ProjectState` | 100 % | NY |
| `SBADistrictOffice` | 100 % | NEW YORK DISTRICT OFFICE |
| `LoanStatus` | 100 % | EXEMPT |
| `GrossChargeOffAmount` | 100 % | 0.0 |
| `status` | 100 % | performing |
| `FirstDisbursementDate` | 100 % | 2024-01-05 |
| `ProjectCounty` | 100 % | NEW YORK |
| `BusinessAge` | 100 % | Existing or more than 2 years old |
| `BusinessType` | 100 % | CORPORATION |
| `CollateralInd` | 99 % | N |
| `SBAGuaranteedApproval` | 90 % | 127500.0 |
| `BankFDICNumber` | 81 % | 34997 |
| `PaidInFullDate` | 70 % | 2005-07-31 |
| `initial_rate` | 43 % | 13.25 |
| `SoldSecMrktInd` | 26 % | Y |
| `ChargeOffDate` | 12 % | 2009-08-18 |
| `CDC_Name` | 10 % | Florida First Capital Finance Corporation, Inc. |
| `ThirdPartyLender_Name` | 10 % | Wachovia Bank, National Association |
| `ThirdPartyDollars` | 10 % | 762982.0 |
| `FranchiseName` | 8 % | KARS Petro Distributors, LLC (Multi-Brand) Dealer Supply Ag… |

### loans · `cdfi` — 1,590,003 rows

*CDFI Fund TLR: ~1M loan-level CDFI loans per year with rate, term, NAICS and loan_status (FY2015, FY2018+)* · segment `small_business` · grain `loan` · cadence: annual (~December) · history: FY2015

<details><summary>Source notes (module docstring)</summary>

```
CDFI Fund Transaction Level Report (TLR) public releases — ~1M loan-level records per fiscal year from certified CDFIs.

https://www.cdfifund.gov/documents/data-releases : one zip per FY (FY2015, FY2018-FY2022 online; `tlr_fyNN_release.csv`
~300 MB) with masked org_id, trans_id, original amount, FIPS, investee type (BUS business / IND individual / CDFI), origination
date, purpose, interest rate and type, points / fees, amortisation type, term, guarantee, NAICS name, business age, entity
structure, **loan_status** (ACTIVE / CLOSED / SOLD / CHARGEDOFF / REFIN / RESTRUCT), revenue, project cost.

We keep business-purpose loans (investee_type BUS, purpose not home-purchase/consumer), one `loans` row per
(fiscal year, org_id, trans_id) — org_ids are masked per release, so cross-year linking is not attempted — and a charge_off /
payoff / restructure event from loan_status (event dated to the fiscal-year end since no event date is reported). Charge-offs
are known to be under-reported in-year; use rates by origination vintage with that caveat.
```

</details>

Dates: `origination_date` 1899-12-31 → 2022-12-31; `maturity_date` 1979-11-01 → 2106-03-31

| column | filled | example |
|---|---|---|
| `loan_id` | 100 % | cdfi:2015:2930:1 |
| `loan_key` | 100 % | cdfi:2015:2930:1 |
| `grain` | 100 % | cdfi_loan |
| `industry_scheme` | 100 % | free_text |
| `industry` | 49 % | 112120 |
| `country` | 100 % | US |
| `state` | 100 % | 00 |
| `facility_type` | 100 % | term_loan |
| `lien` | 100 % | first |
| `currency` | 100 % | USD |
| `original_amount` | 100 % | 145000.0 |
| `reference_rate` | 90 % | fixed |
| `coupon_fixed` | 34 % | 9.0 |
| `origination_date` | 52 % | 2011-11-30 00:00:00 |
| `maturity_date` | 45 % | 2010-08-02 04:30:00 |
| `lender` | 100 % | cdfi org 2930 |

Never filled: `borrower_id`, `borrower_key`, `borrower_name`, `sponsor`, `industry_code`, `spread_bps`, `floor_bps`, `pik_rate`, `rating_orig`, `covenant_lite`

`grain`: cdfi_loan (1,590,003)
`industry_scheme`: free_text (1,590,003)
`facility_type`: term_loan (1,532,524), revolver (57,479)
`lien`: first (1,590,003)
`currency`: USD (1,590,003)
`reference_rate`: fixed (1,436,531), None (153,472)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `fy` | 100 % | 2017 |
| `status` | 100 % | paid_off |
| `purpose` | 100 % | MICRO |
| `fips` | 100 % | 37119001508 |
| `amort` | 100 % | OTHER |
| `guarantee` | 95 % | NONE |
| `entity` | 94 % | FORPROFIT |
| `fees` | 94 % | 0 |
| `points` | 91 % | 0 |
| `revenue` | 74 % | 12000 |
| `established` | 49 % | 5/19/2021 |
| `award` | 49 % | Joint FA-RRP Award |
| `project_cost` | 44 % | 3000 |
| `rate` | 39 % | 0.038 |

### loans · `bdc` — 373,559 rows

*SEC BDC data sets: schedules of investments for ~130 BDCs (loan-level marks, PIK, rates)* · segment `middle_market` · grain `fund_holding` · cadence: monthly (SEC refresh); filings quarterly · history: 2022-08 reporting periods (10-K comparatives reach back one year)

<details><summary>Source notes (module docstring)</summary>

```
SEC BDC data sets — schedules of investments (XBRL soi.tsv) for every business development company.

https://www.sec.gov/data-research/sec-markets-data/bdc-data-sets : quarterly zips 2022q4-2025q4 then monthly
YYYY_MM_bdc.zip, each holding soi.tsv (one row per XBRL fact context: BDC × observation date × axis member).
Rows on the "Investment, Identifier Axis" are individual holdings: free text like
"Borrower, LLC | First lien senior secured revolving loan", with principal, cost, fair value, all-in rate,
PIK rate, floor, basis spread, maturity and acquisition date when the filer tags them.

We emit one `loans` row per (BDC, identifier) and one `loan_observations` row per (BDC, identifier, ddate),
deduplicated across filings by latest `filed`. Identifier text is parsed heuristically into borrower,
facility type, lien and spread; the raw text is kept in `extra`. Non-accrual is not a typed fact; it is
flagged from the identifier text or from the XBRL footnotes attached to the holding's facts
(datasets/num.tsv, `footnote_nonaccrual`), and filers' company-level non-accrual tags become per-BDC and
all-BDC series in `macro_series` (`bdc_nonaccrual:*`). Fair value / cost carry two labels across files
('Initial fair value of Investment' / 'Adjusted cost basis' vs 'Investment Owned, Fair Value' / '..., Cost');
prices are suppressed for undrawn commitments, par not in cost units and filing-wide scale errors.
The whole history is rebuilt on every run (fast: the files are small) so comparatives restated in later
filings win. See docs/sources.md for counts and caveats.
```

</details>

Dates: `origination_date` 2006-12-11 → 2035-04-03; `maturity_date` 1899-12-31 → 2124-12-10

| column | filled | example |
|---|---|---|
| `loan_id` | 100 % | cdec4eb0919dfe26 |
| `loan_key` | 100 % | cdec4eb0919dfe26 |
| `grain` | 100 % | fund_holding |
| `borrower_key` | 100 % | digitalguardian |
| `borrower_name` | 100 % | Digital Guardian |
| `industry_scheme` | 100 % | free_text |
| `industry` | 19 % | LLC, LLC interest |
| `facility_type` | 83 % | equity |
| `lien` | 65 % | first |
| `currency` | 100 % | USD |
| `spread_bps` | 70 % | 650.0 |
| `reference_rate` | 42 % | PRIME |
| `floor_bps` | 22 % | 100.0 |
| `pik_rate` | 7 % | 1.0 |
| `origination_date` | 6 % | 2018-07-18 00:00:00 |
| `maturity_date` | 46 % | 2024-03-01 00:00:00 |
| `lender` | 100 % | GOLUB CAPITAL BDC, INC. |

Never filled: `borrower_id`, `sponsor`, `industry_code`, `country`, `state`, `original_amount`, `coupon_fixed`, `rating_orig`, `covenant_lite`

`grain`: fund_holding (373,559)
`industry_scheme`: free_text (373,559)
`facility_type`: term_loan (175,815), None (62,672), revolver (45,005), ddtl (37,308), equity (26,562), pref (9,988), bond (5,935), second_lien (5,918), unitranche (4,356)
`lien`: first (232,035), None (131,120), second (5,996), subordinated (4,317), unsecured (91)
`currency`: USD (373,559)
`reference_rate`: None (215,548), SOFR (154,801), PRIME (3,210)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `identifier` | 100 % | Non-controlled/Non-affiliated investments Debt Investments … |
| `cik` | 100 % | 1860424 |
| `facility_text` | 91 % | non-controlled/non-affiliated Secured Debt Electronic Equip… |

### loans · `nport` — 348,296 rows

*SEC N-PORT bulk: quarterly loan-level holdings of ~250 loan funds (marks, default/PIK/arrears flags, LoanX ids)* · segment `bsl` · grain `fund_holding` · cadence: quarterly (SEC posts ~2 months after quarter end) · history: 2019Q4

<details><summary>Source notes (module docstring)</summary>

```
SEC Form N-PORT bulk data sets — quarterly loan-level marks for every registered fund that holds corporate loans.

https://www.sec.gov/data-research/sec-markets-data/form-n-port-data-sets : one zip per quarter 2019q4+ (230-690 MB).
Public NPORT-P filings only (third month of each fund quarter, 60-day lag), so each fund contributes one holdings
snapshot per quarter. Tables used: SUBMISSION (report date), REGISTRANT (CIK, name), FUND_REPORTED_INFO (series,
net assets), FUND_REPORTED_HOLDING (issuer, LEI, CUSIP, balance, fair value, % NAV, asset category, issuer type,
level), IDENTIFIERS (ISIN / LoanX "LX" ids), DEBT_SECURITY (maturity, coupon type, all-in rate, IS_DEFAULT,
interest-in-arrears, PIK flag).

Filter: ASSET_CAT = LON and ISSUER_TYPE = CORP (the other 900k LON rows per quarter are marketplace consumer loans),
balance >= $25k, issuer name not an id string. ~110k holdings per quarter across ~250 loan funds (BKLN, SRLN,
FTSL, Fidelity, Eaton Vance, T. Rowe, Nuveen, Lord Abbett, CION Ares, Carlyle Tactical, KKR, Blackstone, Apollo,
Blue Owl interval funds ...). `loan_key` = LoanX id when present, else CUSIP, else ISIN, else a hash of
issuer + title, so the same loan held by several funds lines up for cross-fund mark dispersion.
The 952 MB holdings TSV is streamed through DuckDB from an extracted temp dir, never loaded whole.
```

</details>

Dates: `maturity_date` 2011-06-08 → 2199-12-31

| column | filled | example |
|---|---|---|
| `loan_id` | 100 % | LX154802 |
| `loan_key` | 100 % | LX154802 |
| `grain` | 100 % | fund_holding |
| `borrower_id` | 100 % | N/A |
| `borrower_key` | 100 % | N/A |
| `borrower_name` | 100 % | Henry Holdings, Inc. |
| `country` | 100 % | US |
| `facility_type` | 100 % | term_loan |
| `lien` | 14 % | first |
| `currency` | 100 % | USD |
| `reference_rate` | 91 % | SOFR |
| `maturity_date` | 100 % | 2023-10-05 00:00:00 |

Never filled: `sponsor`, `industry_code`, `industry_scheme`, `industry`, `state`, `original_amount`, `spread_bps`, `floor_bps`, `coupon_fixed`, `pik_rate`, `origination_date`, `rating_orig`, `covenant_lite`, `lender`

`grain`: fund_holding (348,296)
`facility_type`: term_loan (306,880), ddtl (15,955), revolver (15,801), second_lien (7,213), bond (1,673), unitranche (579), equity (192), pref (3)
`lien`: None (299,714), first (36,850), second (7,411), subordinated (4,210), unsecured (111)
`currency`: USD (317,814), EUR (22,656), GBP (5,462), CAD (963), SEK (389), AUD (339), DKK (321), NOK (104), NZD (58), IDR (53), PLN (38), JPY (22), AED (21), CHF (12), CNY (9), COP (8), HKD (8), SAR (7), ZAR (6), UZS (3), JMD (2), ISK (1)
`reference_rate`: SOFR (273,662), fixed (44,381), None (30,253)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `title` | 100 % | IMPERIAL DADE TERM 1LN 06/11/2026 |
| `cusip` | 100 % | 05550HAB1 |
| `isin` | 100 % | US05550HAB15 |
| `loanx` | 100 % | NaN |

### loans · `edgar_debt` — 253,152 rows

*EDGAR financial statement & notes data sets: facility-level debt facts (revolver capacity vs drawn, margins, maturities), 2009+* · segment `large_corporate` · grain `loan` · cadence: monthly · history: 2009

<details><summary>Source notes (module docstring)</summary>

```
EDGAR Financial Statement & Notes data sets — facility-level debt facts (revolver capacity vs drawn, margins, maturities).

https://www.sec.gov/data-research/sec-markets-data/financial-statement-notes-data-sets : quarterly zips 2009q1-2025q3, then monthly
`YYYY_MM_notes.zip` (≈28 GB in all; 300-700 MB each). Unlike the XBRL frames API (`edgar_revolvers`, company totals only), the notes
sets keep *dimensioned* facts: `num.tsv`/`txt.tsv` rows carry a `dimh` hash that `dim.tsv` resolves to segments such as
`CreditFacility=RevolvingCreditFacility;LineOfCreditFacility=SusserBankCreditAgreement;VariableRate=SecuredOvernightFinancingRateSofr;`
(axis and member names lose their `Axis`/`Member` suffix and namespace prefix).

fetch: each zip is downloaded, filtered to the debt tags below (facts with a facility axis, plus the company-level totals) and joined
to `sub.tsv` (10-K / 10-Q / 20-F / 40-F only, consolidated registrant only). The filtered facts land in `raw/edgar_debt/facts/<period>.parquet`
(a few MB) and the zip is deleted unless CORPCREDIT_KEEP_FSN_ZIPS=1. Published periods are immutable; the two newest are re-checked weekly.

transform: a facility = CIK × the sorted facility-axis members (DebtInstrument, CreditFacility, LongtermDebtType, LineOfCreditFacility,
ShortTermDebtType, LegalEntity, ConsolidatedEntities). Amounts come from facts with no other axis; spreads and fees also from facts with
Range (pricing-grid min/max), VariableRate (reference rate) or filer-specific grid axes.
  loans              one row per facility: facility type / lien / reference rate parsed from member names, latest point spread (or grid
                     minimum), maturity, max capacity or face, covenant text where tagged.
  loan_observations  facility × period end: par = capacity (or face / carrying), funded = drawn (or capacity − remaining, or carrying),
                     utilisation, remaining, letters of credit, stated / effective rate, commitment fee in `extra`.
Limits: tagging is filer-specific (member names are not standardised across companies but are stable within one), text blocks are
truncated in the data set so covenant ratios are only available where a filer tags DebtInstrumentCovenantDescription-type facts.
```

</details>

Dates: `maturity_date` 1989-10-30 → 2126-07-15

| column | filled | example |
|---|---|---|
| `loan_id` | 100 % | fsn:1126328:DebtInstrument=SurplusNotesPayable8PercentDue20… |
| `loan_key` | 100 % | fsn:1126328:DebtInstrument=SurplusNotesPayable8PercentDue20… |
| `grain` | 100 % | facility |
| `borrower_id` | 100 % | 1126328 |
| `borrower_key` | 100 % | principalfinancialgroupinc |
| `borrower_name` | 100 % | PRINCIPAL FINANCIAL GROUP INC |
| `industry_code` | 98 % | 6321 |
| `industry_scheme` | 100 % | sic |
| `country` | 100 % | US |
| `state` | 94 % | IA |
| `facility_type` | 100 % | other |
| `lien` | 33 % | unsecured |
| `currency` | 100 % | USD |
| `original_amount` | 100 % | 100000000.0 |
| `spread_bps` | 11 % | 140.0 |
| `reference_rate` | 9 % | LIBOR |
| `maturity_date` | 18 % | 2027-08-15 00:00:00 |

Never filled: `sponsor`, `industry`, `floor_bps`, `coupon_fixed`, `pik_rate`, `origination_date`, `rating_orig`, `covenant_lite`, `lender`

`grain`: facility (253,152)
`industry_scheme`: sic (253,152)
`facility_type`: bond (94,621), other (71,378), revolver (49,264), term_loan (36,897), ddtl (992)
`lien`: None (170,292), unsecured (50,876), first (25,849), subordinated (5,277), second (858)
`currency`: USD (253,152)
`reference_rate`: None (231,276), LIBOR (15,058), SOFR (4,125), PRIME (2,369), EURIBOR (284), CDOR (34), SONIA (6)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `members` | 100 % | {"DebtInstrument": "SeniorUnsecuredNotes4.63PercentDueDecem… |
| `first_seen` | 100 % | 2011-12-31 |
| `last_seen` | 100 % | 2015-09-30 |
| `revolver_capacity_tagged` | 100 % | false |
| `spread_bps_max` | 11 % | 225.0 |
| `spread_bps_min` | 11 % | 135.0 |
| `term` | 6 % | P5Y |
| `rate_basis` | 4 % | Bank's prime rate plus 2% (resulting in a rate of 5% |
| `collateral` | 1 % | unsecured |
| `covenant` | 1 % | $20.0 |

### loans · `exim` — 53,062 rows

*EXIM Bank authorizations: deal-level exposure, disbursement and outstanding (utilisation), FY2007+* · segment `large_corporate` · grain `facility` · cadence: quarterly · history: FY2007

<details><summary>Source notes (module docstring)</summary>

```
Export-Import Bank authorizations (data.gov) — deal-level guarantees, insurance, loans and working-capital facilities since
FY2007 with approved, disbursed, undisbursed and outstanding exposure (utilisation evidence for EAD), term, borrower / lender /
exporter names, NAICS, direct-loan rate. No claims / default field is published. https://catalog.data.gov/dataset/authorizations-from-10-01-2006-thru-06-30-2025
```

</details>

Dates: `origination_date` 2005-02-15 → 2026-09-22; `maturity_date` 2006-02-24 → 2031-06-29

| column | filled | example |
|---|---|---|
| `loan_id` | 100 % | exim:08003048XA0002 |
| `loan_key` | 100 % | exim:08003048XA0002 |
| `grain` | 100 % | facility |
| `borrower_key` | 100 % | privateexportfundingcorporation |
| `borrower_name` | 100 % | Private Export Funding Corporation |
| `industry_code` | 97 % | 5088 |
| `industry_scheme` | 100 % | naics |
| `industry` | 97 % | Transportation Equipment and Supplies - Except Moto |
| `country` | 100 % | Private Export Funding Corp. |
| `facility_type` | 100 % | other |
| `lien` | 100 % | unsecured |
| `currency` | 100 % | USD |
| `original_amount` | 100 % | 24500000.0 |
| `coupon_fixed` | 1 % | 4.28 |
| `origination_date` | 100 % | 2006-11-29 00:00:00 |
| `maturity_date` | 99 % | 2011-12-15 00:00:00 |
| `lender` | 41 % | Private Export Funding Corporation |

Never filled: `borrower_id`, `sponsor`, `state`, `spread_bps`, `reference_rate`, `floor_bps`, `pik_rate`, `rating_orig`, `covenant_lite`

`grain`: facility (53,062)
`industry_scheme`: naics (53,062)
`facility_type`: other (46,411), revolver (6,268), term_loan (383)
`lien`: unsecured (53,062)
`currency`: USD (53,062)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `program` | 100 % | Insurance |
| `policy_type` | 100 % | EXP |
| `term` | 100 % | Short Term |
| `disbursed` | 100 % | 0.0 |
| `undisbursed` | 100 % | 0.0 |
| `outstanding` | 100 % | 0.0 |
| `exporter` | 100 % | Altronic Research, Inc. |
| `cancelled` | 100 % | No |
| `fiscal_year` | 100 % | 2015 |
| `utilisation` | 97 % | 0.0 |

### loans · `ssbci` — 30,178 rows

*Treasury SSBCI 1.0 + 2.0 transaction datasets (small-business loans with loss fields)* · segment `small_business` · grain `loan` · cadence: annual (2.0 reports ~August) · history: 2011

<details><summary>Source notes (module docstring)</summary>

```
Treasury State Small Business Credit Initiative — transaction-level small-business loans and investments with loss fields.

SSBCI 1.0 (2011-2016): https://home.treasury.gov/system/files/256/SSBCI-Transactions-Dataset.csv — 21,962 rows (20,339 loans /
1,623 VC) with amount, guarantee / collateral support, NAICS, zip, revenue, FTE, lender name/type, `optional_active` and
`optional_dollars_lost`. SSBCI 2.0 (2022-2024 annual reports): https://home.treasury.gov/system/files/256/SSBCI-Capital-2022-2024-AR-Dataset.xlsx
— 11,168 rows with Loan Type, Loan Term, Interest Rate Variability, Security Type, revenue, FTE and `SSBCI Funds Lost`.
Borrower names are removed. Loans (not VC) land in `loans`; rows with a reported loss land in `credit_events` as charge_off
(loss_amount = funds lost; recovery_rate relative to the SSBCI-supported amount, a lower bound).
```

</details>

Dates: `origination_date` 2011-02-17 → 2024-12-31; `maturity_date` 2023-03-29 → 2053-12-14

| column | filled | example |
|---|---|---|
| `loan_id` | 100 % | ssbci1:AL_2012_LGP_1 |
| `loan_key` | 100 % | ssbci1:AL_2012_LGP_1 |
| `grain` | 100 % | ssbci_loan |
| `industry_code` | 100 % | 722511 |
| `industry_scheme` | 100 % | naics |
| `country` | 100 % | US |
| `state` | 100 % | AL |
| `facility_type` | 100 % | term_loan |
| `lien` | 100 % | first |
| `currency` | 100 % | USD |
| `original_amount` | 100 % | 500000.0 |
| `reference_rate` | 21 % | fixed |
| `origination_date` | 100 % | 2012-02-10 00:00:00 |
| `maturity_date` | 33 % | 2042-08-15 00:00:00 |
| `lender` | 100 % | Southern States Bank |

Never filled: `borrower_id`, `borrower_key`, `borrower_name`, `sponsor`, `industry`, `spread_bps`, `floor_bps`, `coupon_fixed`, `pik_rate`, `rating_orig`, `covenant_lite`

`grain`: ssbci_loan (30,178)
`industry_scheme`: naics (30,178)
`facility_type`: term_loan (29,594), revolver (584)
`lien`: first (30,178)
`currency`: USD (30,178)
`reference_rate`: None (23,912), fixed (6,266)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `program_type` | 100 % | CAP |
| `revenue` | 100 % | 2608139 |
| `fte` | 100 % | 0 |
| `program_name` | 67 % | New York Capital Access Program |
| `guaranteed_amount` | 67 % | 0 |
| `collateral_support` | 67 % | 0 |
| `year_incorporated` | 67 % | 2012 |
| `zip` | 67 % | 10002 |
| `LMI` | 67 % | LMI |
| `metro` | 67 % | Metro |
| `status` | 67 % | performing |
| `lender_type` | 67 % | Other |
| `jurisdiction` | 33 % | Georgia |
| `program` | 33 % | Georgia CDFI Program |
| `purpose` | 33 % | Purchase existing building |
| `year_opened` | 33 % | 2019 |
| `loan_type` | 33 % | Term with a specified repayment schedule and a fixed or flo… |
| `ssbci_expended` | 33 % | 585000 |
| `reporting_year` | 33 % | 2024 |
| `security` | 0 % | Other |

### loans · `edgar_revolvers` — 3,275 rows

*EDGAR XBRL frames: public-company revolver capacity vs drawn by quarter (utilisation / CCF evidence, 2009+)* · segment `large_corporate` · grain `borrower` · cadence: quarterly (frames update as filings arrive) · history: 2009

<details><summary>Source notes (module docstring)</summary>

```
EDGAR XBRL frames — public-company revolver capacity vs drawn, a utilisation / CCF panel 2009+.

https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{YYYY}Q{N}I.json returns every filer's non-dimensioned instant fact for
that calendar quarter. Tags: LineOfCreditFacilityMaximumBorrowingCapacity (commitment), LineOfCreditFacilityRemainingBorrowingCapacity
(undrawn), LongTermLineOfCredit / LineOfCredit / LineOfCreditFacilityFairValueOfAmountOutstanding (drawn). Only company-level totals
(facility-level facts are dimensioned and live in the FS&Notes data sets). ~200-500 filers per quarter per tag. One `loans` row per
CIK (revolver) and one `loan_observations` row per CIK × quarter with par = capacity, funded = drawn (= capacity - remaining when
drawn is not tagged), utilisation in `extra`. The 2020Q1-Q2 draw-down spike is the public CCF stress evidence.
```

</details>

| column | filled | example |
|---|---|---|
| `loan_id` | 100 % | xbrl:1019650:revolver |
| `loan_key` | 100 % | xbrl:1019650:revolver |
| `grain` | 100 % | facility |
| `borrower_id` | 100 % | 1019650 |
| `borrower_key` | 100 % | centruefinancialcorp |
| `borrower_name` | 100 % | CENTRUE FINANCIAL CORP |
| `facility_type` | 100 % | revolver |
| `currency` | 100 % | USD |
| `original_amount` | 100 % | 20300000.0 |

Never filled: `sponsor`, `industry_code`, `industry_scheme`, `industry`, `country`, `state`, `lien`, `spread_bps`, `reference_rate`, `floor_bps`, `coupon_fixed`, `pik_rate`, `origination_date`, `maturity_date`, `rating_orig`, `covenant_lite`, `lender`

`grain`: facility (3,275)
`facility_type`: revolver (3,275)
`currency`: USD (3,275)

`extra` JSON keys (sample of 3,275):

| key | filled | example |
|---|---|---|
| `source` | 100 % | XBRL frames; company-level revolver totals |
| `last_frame` | 100 % | 2014Q1 |

### loans · `mslp` — 1,831 rows

*Fed Main Street Lending Program: 1,835-loan 2020 tape + MS Facilities LLC charge-off anchors* · segment `middle_market` · grain `loan` · cadence: static (tape final 2021-04); LLC statements annual · history: 2020

<details><summary>Source notes (module docstring)</summary>

```
Federal Reserve Main Street Lending Program — the 1,835-loan transaction tape (2020 originations) plus facility-level
performance from the MS Facilities 2020 LLC audited statements.

Tape: https://www.federalreserve.gov/publications/files/mslp-transaction-specific-disclosures-04-12-21.xlsx (final; the Board
stopped transaction-level disclosure after April 2021). Fields: facility (MSNLF / MSPLF / MSELF / NONLF), lender, borrower name
and city/state, origination and participation dates, loan principal, participation principal, maturity, rate, fee.
Performance was never published per loan; the LLC statements give cumulative charge-offs and the allowance by facility. Those
anchors are keyed into reference_tables (stress_anchor) here so the cohort's ~7-8 % cumulative loss can be used as a mid-market
2020-vintage check. Borrower names are real, so this tape can be matched to bankruptcy / UCC / WARN events downstream.
```

</details>

Dates: `origination_date` 2020-07-01 → 2021-01-05; `maturity_date` 2025-07-01 → 2026-01-05

| column | filled | example |
|---|---|---|
| `loan_id` | 100 % | mslp:78172981a0c84e44 |
| `loan_key` | 100 % | mslp:78172981a0c84e44 |
| `grain` | 100 % | facility |
| `borrower_key` | 100 % | cherrytreedentalllc |
| `borrower_name` | 100 % | Cherry Tree Dental, LLC |
| `country` | 100 % | US |
| `state` | 100 % | WI |
| `facility_type` | 100 % | term_loan |
| `lien` | 100 % | first |
| `currency` | 100 % | USD |
| `original_amount` | 100 % | 12300000.0 |
| `spread_bps` | 100 % | 300.0 |
| `reference_rate` | 100 % | LIBOR |
| `origination_date` | 100 % | 2020-07-01 00:00:00 |
| `maturity_date` | 100 % | 2025-07-01 00:00:00 |
| `lender` | 100 % | Starion Bank |

Never filled: `borrower_id`, `sponsor`, `industry_code`, `industry_scheme`, `industry`, `floor_bps`, `coupon_fixed`, `pik_rate`, `rating_orig`, `covenant_lite`

`grain`: facility (1,831)
`facility_type`: term_loan (1,831)
`lien`: first (1,831)
`currency`: USD (1,831)
`reference_rate`: LIBOR (1,831)

`extra` JSON keys (sample of 1,831):

| key | filled | example |
|---|---|---|
| `facility` | 100 % | MSPLF |
| `participation_principal` | 100 % | 47500000.0 |
| `all_in_rate` | 100 % | 0.0314 |
| `fee` | 100 % | 500000 |
| `lender_rssd` | 100 % | 814430 |
| `borrower_city` | 100 % | Miramar |
| `participation_date` | 100 % | 11/17/2020 |
| `note` | 100 % | 5-year loans, principal deferred 2 years, 15/15/70 amortisa… |

### loans · `etf_holdings` — 1,126 rows

*Daily ETF holdings (SRLN, FTSL loans by LoanX id; JAAA AAA CLO tranches by CUSIP), archived per day* · segment `bsl` · grain `fund_holding` · cadence: daily (archive grows one file per fund per day) · history: from first run (2026-11-20)

<details><summary>Source notes (module docstring)</summary>

```
Daily ETF holdings files — loan-level prices for a few hundred BSL names, keyed by LoanX id, archived every run.

SRLN (State Street Blackstone Senior Loan ETF): xlsx with Name, Identifier (LX…), FIGI, Weight, Coupon, Maturity, Par Value,
Market Value; "As of DD-Mon-YYYY" in the header block. FTSL (First Trust Senior Loan Fund): the holdings page's HTML table
(Security Name, Identifier LX…, CUSIP, Shares/Quantity, Market Value, Weighting); the export button is a JS postback so the
table is parsed instead. Nobody publishes history, so each day's file is kept under data/raw/etf_holdings/<ticker>/<date>.*
and the whole archive is rebuilt into loan_observations (price = market value / par). BKLN's CSV returns 406 to scripts.
JAAA (Janus Henderson AAA CLO ETF, added 2026-12-18): the full-holdings page's HTML table ("Full Portfolio Holdings (As of …)",
Cusip, Quantity (par), Market Value, Weight %), ~680 CLO tranches keyed by CUSIP (`loan_key` 'CUSIP:<cusip>', grain `tranche`,
facility_type `clo_tranche`) — AAA CLO mark-to-market, a CLO-spread / liquidity stress signal. Its `?download` link returns the same page.
```

</details>

Dates: `maturity_date` 2027-09-30 → 2033-11-25

| column | filled | example |
|---|---|---|
| `loan_id` | 100 % | LX256054 |
| `loan_key` | 100 % | LX256054 |
| `grain` | 100 % | fund_holding |
| `borrower_key` | 100 % | skopimaconsilioparentadvdistl1lusd |
| `borrower_name` | 100 % | SKOPIMA CONSILIO PARENT ADVDIS |
| `facility_type` | 100 % | term_loan |
| `lien` | 41 % | first |
| `currency` | 100 % | USD |
| `maturity_date` | 14 % | 2028-05-08 00:00:00 |

Never filled: `borrower_id`, `sponsor`, `industry_code`, `industry_scheme`, `industry`, `country`, `state`, `original_amount`, `spread_bps`, `reference_rate`, `floor_bps`, `coupon_fixed`, `pik_rate`, `origination_date`, `rating_orig`, `covenant_lite`, `lender`

`grain`: tranche (665), fund_holding (461)
`facility_type`: clo_tranche (665), term_loan (460), bond (1)
`lien`: None (665), first (461)
`currency`: USD (1,126)

`extra` JSON keys (sample of 1,126):

| key | filled | example |
|---|---|---|
| `name` | 100 % | Benefit Street Partners CLO XXXVIII A 5.38403% 25-JAN-2038,… |
| `first_seen` | 100 % | 2026-12-18 |
| `cusip` | 59 % | 08183FAA6 |

## loan_observations

Loan × as-of observations: par / funded / cost / fair value / price / coupon / status. Join to `loans` on (loan_id, source).

### loan_observations · `nport` — 1,923,695 rows

*SEC N-PORT bulk: quarterly loan-level holdings of ~250 loan funds (marks, default/PIK/arrears flags, LoanX ids)* · segment `bsl` · grain `fund_holding` · cadence: quarterly (SEC posts ~2 months after quarter end) · history: 2019Q4

<details><summary>Source notes (module docstring)</summary>

```
SEC Form N-PORT bulk data sets — quarterly loan-level marks for every registered fund that holds corporate loans.

https://www.sec.gov/data-research/sec-markets-data/form-n-port-data-sets : one zip per quarter 2019q4+ (230-690 MB).
Public NPORT-P filings only (third month of each fund quarter, 60-day lag), so each fund contributes one holdings
snapshot per quarter. Tables used: SUBMISSION (report date), REGISTRANT (CIK, name), FUND_REPORTED_INFO (series,
net assets), FUND_REPORTED_HOLDING (issuer, LEI, CUSIP, balance, fair value, % NAV, asset category, issuer type,
level), IDENTIFIERS (ISIN / LoanX "LX" ids), DEBT_SECURITY (maturity, coupon type, all-in rate, IS_DEFAULT,
interest-in-arrears, PIK flag).

Filter: ASSET_CAT = LON and ISSUER_TYPE = CORP (the other 900k LON rows per quarter are marketplace consumer loans),
balance >= $25k, issuer name not an id string. ~110k holdings per quarter across ~250 loan funds (BKLN, SRLN,
FTSL, Fidelity, Eaton Vance, T. Rowe, Nuveen, Lord Abbett, CION Ares, Carlyle Tactical, KKR, Blackstone, Apollo,
Blue Owl interval funds ...). `loan_key` = LoanX id when present, else CUSIP, else ISIN, else a hash of
issuer + title, so the same loan held by several funds lines up for cross-fund mark dispersion.
The 952 MB holdings TSV is streamed through DuckDB from an extracted temp dir, never loaded whole.
```

</details>

Dates: `as_of` 2019-09-30 → 2026-07-31

| column | filled | example |
|---|---|---|
| `loan_id` | 100 % | nport:2f1851b3e6eccaa4 |
| `loan_key` | 100 % | nport:2f1851b3e6eccaa4 |
| `holder_id` | 100 % | S000031707 |
| `as_of` | 100 % | 2019-10-31 00:00:00 |
| `par` | 100 % | 1700000.0 |
| `funded` | 100 % | 1700000.0 |
| `fair_value` | 100 % | 2205765.89 |
| `price` | 100 % | 129.75093470588237 |
| `coupon_pct` | 100 % | 5.3051 |
| `status` | 100 % | performing |
| `pik` | 100 % | False |

Never filled: `cost`, `days_past_due`, `rating`

`status`: performing (1,906,799), defaulted (16,264), non_accrual (632)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `holder` | 100 % | John Hancock Asset-Based Lending Fund |
| `series` | 100 % | John Hancock Asset-Based Lending Fund |
| `pct_nav` | 100 % | 0.017199588 |
| `level` | 100 % | 3 |
| `coupon_type` | 100 % | Fixed |
| `acc` | 100 % | 0001145549-24-080994 |

### loan_observations · `edgar_debt` — 1,202,472 rows

*EDGAR financial statement & notes data sets: facility-level debt facts (revolver capacity vs drawn, margins, maturities), 2009+* · segment `large_corporate` · grain `loan` · cadence: monthly · history: 2009

<details><summary>Source notes (module docstring)</summary>

```
EDGAR Financial Statement & Notes data sets — facility-level debt facts (revolver capacity vs drawn, margins, maturities).

https://www.sec.gov/data-research/sec-markets-data/financial-statement-notes-data-sets : quarterly zips 2009q1-2025q3, then monthly
`YYYY_MM_notes.zip` (≈28 GB in all; 300-700 MB each). Unlike the XBRL frames API (`edgar_revolvers`, company totals only), the notes
sets keep *dimensioned* facts: `num.tsv`/`txt.tsv` rows carry a `dimh` hash that `dim.tsv` resolves to segments such as
`CreditFacility=RevolvingCreditFacility;LineOfCreditFacility=SusserBankCreditAgreement;VariableRate=SecuredOvernightFinancingRateSofr;`
(axis and member names lose their `Axis`/`Member` suffix and namespace prefix).

fetch: each zip is downloaded, filtered to the debt tags below (facts with a facility axis, plus the company-level totals) and joined
to `sub.tsv` (10-K / 10-Q / 20-F / 40-F only, consolidated registrant only). The filtered facts land in `raw/edgar_debt/facts/<period>.parquet`
(a few MB) and the zip is deleted unless CORPCREDIT_KEEP_FSN_ZIPS=1. Published periods are immutable; the two newest are re-checked weekly.

transform: a facility = CIK × the sorted facility-axis members (DebtInstrument, CreditFacility, LongtermDebtType, LineOfCreditFacility,
ShortTermDebtType, LegalEntity, ConsolidatedEntities). Amounts come from facts with no other axis; spreads and fees also from facts with
Range (pricing-grid min/max), VariableRate (reference rate) or filer-specific grid axes.
  loans              one row per facility: facility type / lien / reference rate parsed from member names, latest point spread (or grid
                     minimum), maturity, max capacity or face, covenant text where tagged.
  loan_observations  facility × period end: par = capacity (or face / carrying), funded = drawn (or capacity − remaining, or carrying),
                     utilisation, remaining, letters of credit, stated / effective rate, commitment fee in `extra`.
Limits: tagging is filer-specific (member names are not standardised across companies but are stable within one), text blocks are
truncated in the data set so covenant ratios are only available where a filer tags DebtInstrumentCovenantDescription-type facts.
```

</details>

Dates: `as_of` 1986-05-31 → 2040-03-31

| column | filled | example |
|---|---|---|
| `loan_id` | 100 % | fsn:1129542:DebtInstrument=FirstMortgageBonds20161986Series… |
| `loan_key` | 100 % | fsn:1129542:DebtInstrument=FirstMortgageBonds20161986Series… |
| `holder_id` | 100 % | 1129542 |
| `as_of` | 100 % | 1986-05-31 00:00:00 |
| `par` | 100 % | 25000000.0 |
| `funded` | 73 % | 84000000.0 |
| `coupon_pct` | 34 % | 8.88 |
| `status` | 100 % | performing |
| `pik` | 100 % | False |

Never filled: `cost`, `fair_value`, `price`, `days_past_due`, `rating`

`status`: performing (1,202,472)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `adsh` | 100 % | 0000950123-10-108118 |
| `form` | 100 % | 10-K |
| `carrying` | 69 % | 100000000.0 |
| `face` | 24 % | 3900000.0 |
| `effective_rate_pct` | 9 % | 3.86 |
| `spread_bps_max` | 8 % | 442.0 |
| `spread_bps` | 8 % | 442.0 |
| `spread_bps_min` | 8 % | 442.0 |
| `utilisation` | 7 % | 0.719 |
| `fv` | 5 % | 275000000.0 |
| `rem` | 3 % | 396000000.0 |
| `curcap` | 3 % | 2560000000.0 |
| `commitment_fee_bps` | 2 % | 15.0 |
| `lc` | 2 % | 72000000.0 |

### loan_observations · `bdc` — 800,270 rows

*SEC BDC data sets: schedules of investments for ~130 BDCs (loan-level marks, PIK, rates)* · segment `middle_market` · grain `fund_holding` · cadence: monthly (SEC refresh); filings quarterly · history: 2022-08 reporting periods (10-K comparatives reach back one year)

<details><summary>Source notes (module docstring)</summary>

```
SEC BDC data sets — schedules of investments (XBRL soi.tsv) for every business development company.

https://www.sec.gov/data-research/sec-markets-data/bdc-data-sets : quarterly zips 2022q4-2025q4 then monthly
YYYY_MM_bdc.zip, each holding soi.tsv (one row per XBRL fact context: BDC × observation date × axis member).
Rows on the "Investment, Identifier Axis" are individual holdings: free text like
"Borrower, LLC | First lien senior secured revolving loan", with principal, cost, fair value, all-in rate,
PIK rate, floor, basis spread, maturity and acquisition date when the filer tags them.

We emit one `loans` row per (BDC, identifier) and one `loan_observations` row per (BDC, identifier, ddate),
deduplicated across filings by latest `filed`. Identifier text is parsed heuristically into borrower,
facility type, lien and spread; the raw text is kept in `extra`. Non-accrual is not a typed fact; it is
flagged from the identifier text or from the XBRL footnotes attached to the holding's facts
(datasets/num.tsv, `footnote_nonaccrual`), and filers' company-level non-accrual tags become per-BDC and
all-BDC series in `macro_series` (`bdc_nonaccrual:*`). Fair value / cost carry two labels across files
('Initial fair value of Investment' / 'Adjusted cost basis' vs 'Investment Owned, Fair Value' / '..., Cost');
prices are suppressed for undrawn commitments, par not in cost units and filing-wide scale errors.
The whole history is rebuilt on every run (fast: the files are small) so comparatives restated in later
filings win. See docs/sources.md for counts and caveats.
```

</details>

Dates: `as_of` 2021-09-30 → 2026-09-30

| column | filled | example |
|---|---|---|
| `loan_id` | 100 % | a3f31a419c46eee3 |
| `loan_key` | 100 % | a3f31a419c46eee3 |
| `holder_id` | 100 % | 1287750 |
| `as_of` | 100 % | 2022-09-30 00:00:00 |
| `par` | 71 % | 4900000.0 |
| `funded` | 71 % | 4900000.0 |
| `cost` | 83 % | 4900000.0 |
| `fair_value` | 88 % | 4900000.0 |
| `price` | 58 % | 100.0 |
| `coupon_pct` | 52 % | 8.37 |
| `status` | 100 % | performing |
| `pik` | 100 % | True |

Never filled: `days_past_due`, `rating`

`status`: performing (795,879), non_accrual (4,391)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `adsh` | 100 % | 0001742313-26-000046 |
| `file` | 100 % | 2026_08_bdc.zip |
| `pct_nav` | 100 % | 0.0010 |
| `price_suppressed` | 11 % | par not in cost units (unfunded or currency) |
| `nonaccrual_source` | 1 % | footnote |

### loan_observations · `edgar_revolvers` — 20,455 rows

*EDGAR XBRL frames: public-company revolver capacity vs drawn by quarter (utilisation / CCF evidence, 2009+)* · segment `large_corporate` · grain `borrower` · cadence: quarterly (frames update as filings arrive) · history: 2009

<details><summary>Source notes (module docstring)</summary>

```
EDGAR XBRL frames — public-company revolver capacity vs drawn, a utilisation / CCF panel 2009+.

https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{YYYY}Q{N}I.json returns every filer's non-dimensioned instant fact for
that calendar quarter. Tags: LineOfCreditFacilityMaximumBorrowingCapacity (commitment), LineOfCreditFacilityRemainingBorrowingCapacity
(undrawn), LongTermLineOfCredit / LineOfCredit / LineOfCreditFacilityFairValueOfAmountOutstanding (drawn). Only company-level totals
(facility-level facts are dimensioned and live in the FS&Notes data sets). ~200-500 filers per quarter per tag. One `loans` row per
CIK (revolver) and one `loan_observations` row per CIK × quarter with par = capacity, funded = drawn (= capacity - remaining when
drawn is not tagged), utilisation in `extra`. The 2020Q1-Q2 draw-down spike is the public CCF stress evidence.
```

</details>

Dates: `as_of` 2009-02-28 → 2026-10-31

| column | filled | example |
|---|---|---|
| `loan_id` | 100 % | xbrl:1019650:revolver |
| `loan_key` | 100 % | xbrl:1019650:revolver |
| `holder_id` | 100 % | 1019650 |
| `as_of` | 100 % | 2009-02-28 00:00:00 |
| `par` | 100 % | 20300000.0 |
| `funded` | 33 % | 3000000.0 |
| `status` | 100 % | performing |
| `pik` | 100 % | False |

Never filled: `cost`, `fair_value`, `price`, `coupon_pct`, `days_past_due`, `rating`

`status`: performing (20,455)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `accn` | 100 % | 0000950170-22-019442 |
| `frame` | 100 % | 2022Q3 |
| `utilisation` | 33 % | 0.7504 |
| `remaining` | 29 % | 896000000.0 |

### loan_observations · `etf_holdings` — 2,760 rows

*Daily ETF holdings (SRLN, FTSL loans by LoanX id; JAAA AAA CLO tranches by CUSIP), archived per day* · segment `bsl` · grain `fund_holding` · cadence: daily (archive grows one file per fund per day) · history: from first run (2026-11-20)

<details><summary>Source notes (module docstring)</summary>

```
Daily ETF holdings files — loan-level prices for a few hundred BSL names, keyed by LoanX id, archived every run.

SRLN (State Street Blackstone Senior Loan ETF): xlsx with Name, Identifier (LX…), FIGI, Weight, Coupon, Maturity, Par Value,
Market Value; "As of DD-Mon-YYYY" in the header block. FTSL (First Trust Senior Loan Fund): the holdings page's HTML table
(Security Name, Identifier LX…, CUSIP, Shares/Quantity, Market Value, Weighting); the export button is a JS postback so the
table is parsed instead. Nobody publishes history, so each day's file is kept under data/raw/etf_holdings/<ticker>/<date>.*
and the whole archive is rebuilt into loan_observations (price = market value / par). BKLN's CSV returns 406 to scripts.
JAAA (Janus Henderson AAA CLO ETF, added 2026-12-18): the full-holdings page's HTML table ("Full Portfolio Holdings (As of …)",
Cusip, Quantity (par), Market Value, Weight %), ~680 CLO tranches keyed by CUSIP (`loan_key` 'CUSIP:<cusip>', grain `tranche`,
facility_type `clo_tranche`) — AAA CLO mark-to-market, a CLO-spread / liquidity stress signal. Its `?download` link returns the same page.
```

</details>

Dates: `as_of` 2026-11-19 → 2026-12-18

| column | filled | example |
|---|---|---|
| `loan_id` | 100 % | LX297652 |
| `loan_key` | 100 % | LX297652 |
| `holder_id` | 100 % | SRLN |
| `as_of` | 100 % | 2026-11-19 00:00:00 |
| `par` | 100 % | 106322930.51 |
| `funded` | 100 % | 106322930.51 |
| `fair_value` | 100 % | 104858863.76 |
| `price` | 100 % | 98.623000002937 |
| `coupon_pct` | 20 % | 6.781 |
| `status` | 100 % | performing |
| `pik` | 100 % | False |

Never filled: `cost`, `days_past_due`, `rating`

`status`: performing (2,760)

`extra` JSON keys (sample of 2,760):

| key | filled | example |
|---|---|---|
| `weight` | 100 % | 0.08 |
| `figi` | 20 % | BBG01R709JM6 |

## credit_events

Dated events per borrower or loan: defaults, bankruptcies, charge-offs, plan recoveries, petition balances, liens, WARN notices, case outcomes. `event_type` says which; check it before counting.

### credit_events · `sba` — 1,535,819 rows

*SBA 7(a) + 504 FOIA loan tapes (loan-level, charge-offs with amounts, 1991+)* · segment `small_business` · grain `loan` · cadence: quarterly · history: FY1991

<details><summary>Source notes (module docstring)</summary>

```
SBA 7(a) and 504 FOIA loan tapes — the only free loan-level US commercial credit dataset with realised losses.

https://data.sba.gov/dataset/7a-504-foia : six CSVs (7(a) by approval-FY block, 504 in two blocks), ~2.1M loans
FY1991 to date, refreshed quarterly with a new `asof_YYMMDD` suffix. Fields include gross approval, SBA guaranteed
share, approval and first-disbursement dates, initial rate (fixed/variable), term, NAICS, borrower state/county,
lender, business age/type, LoanStatus (PIF, CHGOFF, CANCLD, EXEMPT = open, COMMIT), PaidInFullDate,
ChargeOffDate, GrossChargeOffAmount, RevolverStatus.

We emit `loans` (funded loans only: status PIF / CHGOFF / EXEMPT) and `credit_events` (charge_off with loss amount
and date; payoff with date). Charge-off is SBA's post-liquidation figure, i.e. close to net loss on the whole
loan (guaranteed + unguaranteed), so recovery_rate = 1 - GrossChargeOffAmount / GrossApproval is a lower bound
on the true LGD-basis recovery (balance at default < approval). Open loans carry no delinquency state: the right
framing downstream is competing risks (PIF vs CHGOFF vs censored).
```

</details>

Dates: `event_date` 1991-10-08 → 2026-10-22

| column | filled | example |
|---|---|---|
| `event_id` | 100 % | sba:2724fa017eedf5b8:charge_off |
| `loan_id` | 100 % | sba:2724fa017eedf5b8 |
| `borrower_key` | 100 % | longjohnsilvers |
| `borrower_name` | 100 % | LONG JOHN SILVERS |
| `event_date` | 100 % | 1998-02-18 00:00:00 |
| `event_type` | 100 % | charge_off |
| `amount` | 100 % | 278000.0 |
| `loss_amount` | 15 % | 259410.3 |
| `recovery_rate` | 15 % | 0.06686942446043165 |

Never filled: `resolution_date`, `detail`, `extra`

`event_type`: payoff (1,302,058), charge_off (233,761)

### credit_events · `ct_ucc` — 418,791 rows

*Connecticut lien filings: UCC financing statements (lender of record) and tax liens against businesses (active snapshot)* · segment `small_business` · grain `borrower` · cadence: nightly (snapshot of active liens) · history: active liens only

<details><summary>Source notes (module docstring)</summary>

```
Connecticut Secretary of the State lien filings (UCC financing statements, federal / state / municipal tax liens) — business debtors.

Socrata dataset `xfev-8smz` on data.ct.gov (free, no key): https://data.ct.gov/resource/xfev-8smz.json — ~850k ACTIVE liens (lapsed
ones drop out, so this is a snapshot, not a history); the bulk CSV export returns 410, so the SODA API is paged ($limit 50,000, ordered
by id). Columns: debtor business name / address, secured party, `tx_lien_descript` (OFS = UCC financing statement, IRS, LABOR,
MUNICIPAL, DEPT REV SERVS, STATE, JUDGMENT…), `cd_flng_type` (ORIG FIN STMT, AMENDMENT, RELEASE…), dt_accept, dt_lapse.

Output (credit_events, business debtors only, original filings — releases / withdrawals / terminations dropped):
  tax_lien                 IRS, CT Labor (unemployment tax), Revenue Services, state, municipal liens and judgments / attachments — a
                           distress signal for private borrowers (detail = lien type, extra = filer, filing type, lapse date).
  ucc_financing_statement  UCC-1 filings: extra.secured_party = the lender of record — identifies lenders and lender switches.
borrower_key uses `courtlistener_bk.norm_name` with spaces removed, so names join to CourtListener / MSLP / desk tapes the same way.
Template for other states (TX bulk $1,150 + daily updates; ID $125 bi-weekly; most others pay-per-search).
```

</details>

Dates: `event_date` 1888-05-16 → 2026-12-17

| column | filled | example |
|---|---|---|
| `event_id` | 100 % | ctucc:0002976436:AMENDMENT |
| `borrower_key` | 100 % | stanziatos |
| `borrower_name` | 100 % | STANZIATOS |
| `event_date` | 100 % | 2014-08-18 00:00:00 |
| `event_type` | 100 % | tax_lien |
| `detail` | 100 % | municipal AMENDMENT |

Never filled: `loan_id`, `amount`, `loss_amount`, `recovery_rate`, `resolution_date`

`event_type`: ucc_financing_statement (224,724), tax_lien (194,067)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `secured_party` | 100 % | IRS Hartford Connecticut |
| `lien_type` | 100 % | IRS |
| `filing_type` | 100 % | ORIG FIN STMT |
| `lapse` | 100 % | 9999-12-31T00:00:00.000 |
| `city` | 100 % | TRUMBULL |
| `zip` | 100 % | 06611 |
| `ucc_filing_number` | 100 % | 0002861491 |

### credit_events · `cdfi` — 383,486 rows

*CDFI Fund TLR: ~1M loan-level CDFI loans per year with rate, term, NAICS and loan_status (FY2015, FY2018+)* · segment `small_business` · grain `loan` · cadence: annual (~December) · history: FY2015

<details><summary>Source notes (module docstring)</summary>

```
CDFI Fund Transaction Level Report (TLR) public releases — ~1M loan-level records per fiscal year from certified CDFIs.

https://www.cdfifund.gov/documents/data-releases : one zip per FY (FY2015, FY2018-FY2022 online; `tlr_fyNN_release.csv`
~300 MB) with masked org_id, trans_id, original amount, FIPS, investee type (BUS business / IND individual / CDFI), origination
date, purpose, interest rate and type, points / fees, amortisation type, term, guarantee, NAICS name, business age, entity
structure, **loan_status** (ACTIVE / CLOSED / SOLD / CHARGEDOFF / REFIN / RESTRUCT), revenue, project cost.

We keep business-purpose loans (investee_type BUS, purpose not home-purchase/consumer), one `loans` row per
(fiscal year, org_id, trans_id) — org_ids are masked per release, so cross-year linking is not attempted — and a charge_off /
payoff / restructure event from loan_status (event dated to the fiscal-year end since no event date is reported). Charge-offs
are known to be under-reported in-year; use rates by origination vintage with that caveat.
```

</details>

Dates: `event_date` 2017-09-30 → 2022-09-30

| column | filled | example |
|---|---|---|
| `event_id` | 100 % | cdfi:2018:3137:3316:amendment |
| `loan_id` | 100 % | cdfi:2018:3137:3316 |
| `event_date` | 100 % | 2018-09-30 00:00:00 |
| `event_type` | 100 % | amendment |
| `amount` | 100 % | 739588.0 |
| `detail` | 100 % | CDFI TLR FY2018 loan_status; event date = fiscal-year end (… |

Never filled: `borrower_key`, `borrower_name`, `loss_amount`, `recovery_rate`, `resolution_date`, `extra`

`event_type`: payoff (379,238), amendment (2,468), charge_off (1,780)

### credit_events · `fjc_bankruptcy` — 234,119 rows

*FJC Integrated Database: business bankruptcy cases FY2008+ (chapter, size bands, small business, prepack, disposition)* · segment `middle_market` · grain `borrower` · cadence: quarterly (cpbank18on); cpbank08to17 static · history: 2008

<details><summary>Source notes (module docstring)</summary>

```
FJC Integrated Database — bankruptcy cases filed, terminated and pending, FY2008 to present (case level, no debtor names).

https://www.fjc.gov/research/idb/bankruptcy-cases-filed-terminated-and-pending-fy-2008-present : tab-delimited text in two zips,
`textfiles/cpbank08to17.zip` (1.5 GB, static) and `textfiles/cpbank18on_0.zip` (0.9 GB, refreshed quarterly). Codebook:
`codebooks/Bankruptcy IDB Online Codebook rev 02282023.pdf`. The zips use Deflate64 ("enhanced-64k"), which Python's zipfile cannot read:
they are streamed through `unzip -p`. One row per case per snapshot (SNAPSHOT); the latest snapshot per CASEKEY is kept.

Kept: business debtors only — DBTRTYP u (corporation / LLC / LLP) or p (partnership), or NTRDBT b (business debts) when the debtor is not
an individual — filed since 2008. Fields: chapter at filing and now (ORGFLCHP / CRNTCHP, subchapter V in *SUBCHP), small-business and
prepackaged flags, estimated liabilities / assets bands (letters A–M for cases filed since 2007-12: E $1–10m, F $10–50m, G $50–100m,
H $100–500m, I $500m–1bn, J/K > $1bn), scheduled total assets / liabilities when filed, nature of business, debtor county, final
disposition (D1FDSP: A discharge … K dismissed …) and closing date.

Join to CourtListener (`courtlistener_bk`): `extra.join_key` = '<FJC district code>:<DOCKET>' where DOCKET = 2-digit year + 5-digit
sequence ('1:23-bk-10123' in district 3E -> '3E:2310123'); `courtlistener_bk` writes the same key from its courts file's `fjc_court_id`.

Output: credit_events (event_type `bankruptcy_case`, no names) and macro_series monthly counts (`fjc_bk:*`): business chapter 7,
chapter 11, subchapter V, chapter 11 with estimated liabilities ≥ $10m and ≥ $100m.
```

</details>

Dates: `event_date` 2008-01-01 → 2026-09-30; `resolution_date` 2008-01-16 → 2026-10-01

| column | filled | example |
|---|---|---|
| `event_id` | 100 % | fjc:BK09731081338400 |
| `event_date` | 100 % | 2008-05-23 00:00:00 |
| `event_type` | 100 % | bankruptcy_case |
| `amount` | 68 % | 2690000.0 |
| `resolution_date` | 89 % | 2008-08-21 00:00:00 |
| `detail` | 100 % | ch11 -> ch11 |

Never filled: `loan_id`, `borrower_key`, `borrower_name`, `loss_amount`, `recovery_rate`

`event_type`: bankruptcy_case (234,119)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `join_key` | 100 % | 40:2140986 |
| `district` | 100 % | 40 |
| `office` | 100 % | 4 |
| `docket` | 100 % | 2140986 |
| `chapter_filed` | 100 % | 7 |
| `chapter_now` | 100 % | 7 |
| `debtor_type` | 100 % | u |
| `county_fips` | 100 % | 48113 |
| `snapshot` | 100 % | 2022-09-30 |
| `nature_of_debt` | 99 % | b |
| `nature_of_business` | 99 % | n |
| `est_creditors` | 98 % | A |
| `est_liabilities_band` | 98 % | D |
| `est_assets_band` | 98 % | A |
| `disposition` | 89 % | discharge_not_applicable |
| `disposition_date` | 89 % | 2021-11-04 |
| `total_liabilities` | 68 % | 543065.09 |
| `total_assets` | 60 % | 254796.51 |
| `small_business` | 54 % | y |
| `prepack` | 4 % | B |
| `subchapter` | 4 % | VV |
| `lead_case` | 1 % | 031231610716000 |

### credit_events · `courtlistener_bk` — 183,767 rows

*CourtListener bulk dockets: business bankruptcy filings in all US bankruptcy courts (2010+), for private-borrower name matching* · segment `middle_market` · grain `borrower` · cadence: quarterly bulk snapshot · history: 2010

<details><summary>Source notes (module docstring)</summary>

```
Business bankruptcy filings from CourtListener's public bulk data (all US bankruptcy courts), for name-matching private borrowers.

https://com-courtlistener-storage.s3-us-west-2.amazonaws.com/bulk-data/ (public S3 listing, no token): quarterly
`dockets-<YYYY-MM-DD>.csv.bz2` (~5 GB compressed; every docket CourtListener holds, federal and state) and `courts-<date>.csv.bz2`
(court ids; jurisdiction `FB` = the 95 federal bankruptcy courts). Bankruptcy dockets come from PACER RSS feeds and RECAP uploads.

fetch: the newest dockets file is streamed through `bzcat` and Python's csv reader (constant memory; DuckDB buffers a piped CSV whole
and ran out of memory at 19 GB) and filtered to
bankruptcy courts, filed since 2010, main cases only (no 'X v. Y' adversary proceedings) and debtor names that look like businesses
(Inc / LLC / Corp / LP / Holdings …). The filtered extract lands in `raw/courtlistener_bk/bk_business_<date>.parquet`; the 5 GB file is
deleted unless CORPCREDIT_KEEP_BULK=1. Single-threaded bzip2 makes the pass ~20-40 minutes.

transform: `credit_events`, event_type `bankruptcy_filing`, borrower_name = debtor (from case_name), borrower_key = normalised name,
event_date = date filed, extra = court, district state, docket number, PACER case id, CourtListener URL, and
`fjc_join_key` ('<FJC district>:<yy><5-digit seq>') to join the FJC IDB case record (chapter, size band, disposition). Chapter is not in the dockets
file (business cases are mostly chapter 11 or 7); joint-administration cases appear once per debtor entity.
```

</details>

Dates: `event_date` 2010-01-01 → 2026-09-29; `resolution_date` 1984-05-21 → 2026-09-28

| column | filled | example |
|---|---|---|
| `event_id` | 100 % | cl:67038064 |
| `borrower_key` | 100 % | lacklandmhcincomepartners |
| `borrower_name` | 100 % | Lackland MHC Income Partners, LP |
| `event_date` | 100 % | 2010-04-30 00:00:00 |
| `event_type` | 100 % | bankruptcy_filing |
| `resolution_date` | 77 % | 2011-10-19 00:00:00 |
| `detail` | 100 % | txwb 10-51610 |

Never filled: `loan_id`, `amount`, `loss_amount`, `recovery_rate`

`event_type`: bankruptcy_filing (183,767)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `court` | 100 % | ganb |
| `state` | 100 % | GA |
| `docket_number` | 100 % | 12-10018 |
| `pacer_case_id` | 100 % | 904415 |
| `norm_name` | 100 % | wlg 3 |
| `url` | 100 % | https://www.courtlistener.com/docket/57188596/wlg-3-llc/ |
| `snapshot` | 100 % | 2026-09-30 |
| `fjc_join_key` | 100 % | 3E:1210018 |

### credit_events · `warn` — 52,386 rows

*WARN Act layoff / closure notices, ~40 states (Big Local News consolidated file)* · segment `middle_market` · grain `borrower` · cadence: every few hours (upstream); daily here · history: varies by state (most 2016+)

<details><summary>Source notes (module docstring)</summary>

```
WARN Act notices (plant closings / mass layoffs, 60-day advance notice) — consolidated across ~40 states by Big Local News (Stanford).

Big Local News' open pipeline (github.com/biglocalnews/warn-scraper → warn-transformer → warn-github-flow) scrapes state WARN pages every
few hours and commits a standardised file to the `transformer` branch:
https://raw.githubusercontent.com/biglocalnews/warn-github-flow/transformer/data/warn-transformer/processed/consolidated.csv (~8 MB,
~60k notices; columns hash_id, postal_code, company, location, notice_date, effective_date, jobs, is_temporary, is_closure, is_amendment).
State coverage starts at different dates (CA, TX, IL, GA largest), so national counts mix coverage changes with layoffs.

Output: credit_events event_type `warn_notice` (amount = jobs, detail = closure / layoff, borrower_key = norm_name without spaces — joins
to CourtListener / MSLP / CT UCC names), and macro_series `warn:notices` / `warn:jobs` monthly (all states in the file).
```

</details>

Dates: `event_date` 1987-09-01 → 2027-07-01; `resolution_date` 1989-02-03 → 2027-12-17

| column | filled | example |
|---|---|---|
| `event_id` | 100 % | warn:9a5dab18a9c3d3a613b122de850a8957721fcdc5c314418240f584… |
| `borrower_key` | 100 % | rndcsharedservices |
| `borrower_name` | 100 % | RNDC Shared Services LLC |
| `event_date` | 100 % | 2026-07-06 00:00:00 |
| `event_type` | 100 % | warn_notice |
| `amount` | 99 % | 160.0 |
| `resolution_date` | 79 % | 2026-09-04 00:00:00 |
| `detail` | 100 % | layoff AK |

Never filled: `loan_id`, `loss_amount`, `recovery_rate`

`event_type`: warn_notice (52,386)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `state` | 100 % | KS |
| `location` | 100 % | 4 - Workforce Investment Area IV |
| `temporary` | 100 % | NaN |
| `closure` | 100 % | false |

### credit_events · `edgar_events` — 6,159 rows

*EDGAR full-text search: 8-K bankruptcy / triggering-event / forbearance / event-of-default filings per filer (2010+)* · segment `large_corporate` · grain `borrower` · cadence: daily filings; monthly windows refetched for the last 3 months · history: 2010

<details><summary>Source notes (module docstring)</summary>

```
EDGAR full-text search (EFTS) — public-borrower credit events as an event stream.

https://efts.sec.gov/LATEST/search-index?q=<phrase>&forms=8-K&dateRange=custom&startdt=YYYY-MM-DD&enddt=YYYY-MM-DD[&from=N]
(JSON, 100 hits/page, no item filter; the quoted phrase must be URL-encoded). We run four queries per month from 2010:
  "Item 1.03"          -> bankruptcy (filter: items contains 1.03)                    event_type bankruptcy_ch11 (chapter from text later)
  "triggering event"   -> Item 2.04 triggering events (acceleration / default)        event_type payment_default
  "forbearance agreement" / "event of default" (items 1.01 / 2.04 / 8.01)            event_type amendment (forbearance) / covenant_breach
Hits carry CIK, display name, SIC, business state, items, adsh and the primary document name. One row per (adsh, event_type).
Monthly windows older than 3 months are immutable; the current and prior month are refetched. ~10 req/s ceiling (SEC policy).
situation-monitor counts these monthly; here they land per filer in `credit_events` so they can be joined to borrower names
in N-PORT / BDC / MSLP (`borrower_key`).
```

</details>

Dates: `event_date` 2010-01-04 → 2026-12-18

| column | filled | example |
|---|---|---|
| `event_id` | 100 % | 0000950123-10-002364:bankruptcy:0000310316 |
| `borrower_key` | 100 % | canargoenergycorp |
| `borrower_name` | 100 % | CANARGO ENERGY CORP |
| `event_date` | 100 % | 2010-01-14 00:00:00 |
| `event_type` | 100 % | bankruptcy |
| `detail` | 100 % | 8-K items 1.01,1.02,1.03,2.01,3.01,3.03,5.02; query bankrup… |

Never filled: `loan_id`, `amount`, `loss_amount`, `recovery_rate`, `resolution_date`

`event_type`: amendment (2,508), bankruptcy (2,066), covenant_breach (1,482), payment_default (103)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `cik` | 100 % | 0001802749 |
| `adsh` | 100 % | 0001802749-23-000141 |
| `doc` | 100 % | 0001802749-23-000141:zev-20231213.htm |
| `period` | 100 % | 2023-12-13 |
| `file_type` | 100 % | 8-K |
| `sic` | 100 % | 3711 |
| `state` | 100 % | CO |

### credit_events · `edgar_plans` — 5,342 rows

*Chapter 11 disclosure statements on EDGAR: class-level estimated plan recoveries (LGD), 2001+* · segment `large_corporate` · grain `loan` · cadence: as filed; search refreshed monthly · history: 2001

<details><summary>Source notes (module docstring)</summary>

```
Chapter 11 plan recoveries from disclosure statements filed on EDGAR (class-level estimated recovery %, a free LGD source).

The claims-agent sites (Kroll, Stretto, Verita, Angeion) sit behind Cloudflare / reCAPTCHA, so this source uses the copies public
debtors file with the SEC: disclosure statements and plan summaries attached to 8-Ks (EX-99.x, EX-2.x) and to T-3 exchange-offer
filings (EX-99.T3E). EDGAR full-text search finds them:
  https://efts.sec.gov/LATEST/search-index?q="disclosure statement" "projected recovery"&forms=8-K,T-3&dateRange=custom&startdt=2001-01-01&enddt=…
Each exhibit is downloaded once (immutable) and its summary table ("Class | Claim / Interest | Impairment | Estimated Allowed Claims |
Estimated Recovery") parsed: cells are laid out on a column grid (EDGAR HTML splits `$`, number and `%` into separate cells), header rows
are mapped to roles by keyword, and each row starting with a class designation becomes one record; continuation rows are folded in.
Tables in liquidation analyses (hypothetical chapter 7 recoveries) are kept but flagged `scenario = chapter7`.

Output:
  credit_events     one row per (document, class): event_type `plan_recovery`, recovery_rate = midpoint of the estimated range,
                    amount = estimated allowed claims, detail = class + description, extra = range, impairment, claim bucket, doc URL.
                    Bankruptcy counts come from `edgar_events` (event_type `bankruptcy`); this source never adds to them.
  reference_tables  recovery by claim bucket (first lien, second lien, unsecured notes, general unsecured …): mean / sd / n of the
                    latest plan estimate per case, publisher `edgar_ds`.
Limits: public / SEC-reporting debtors only; recoveries are the debtor's plan estimates at solicitation, not realised outcomes.
```

</details>

Dates: `event_date` 2001-09-20 → 2026-11-10; `resolution_date` 2001-09-20 → 2026-11-10

| column | filled | example |
|---|---|---|
| `event_id` | 100 % | 0000013239-19-000022:exhibit991.htm:plan:15:1 |
| `borrower_key` | 100 % | hexioninc |
| `borrower_name` | 100 % | HEXION INC. |
| `event_date` | 100 % | 2019-04-01 00:00:00 |
| `event_type` | 100 % | plan_recovery |
| `amount` | 32 % | 4000000.0 |
| `recovery_rate` | 77 % | 1.0 |
| `resolution_date` | 100 % | 2019-05-29 00:00:00 |
| `detail` | 100 % | Class 1 Other Secured Claims |

Never filled: `loan_id`, `loss_amount`

`event_type`: plan_recovery (5,342)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `cik` | 100 % | 806085 |
| `case_id` | 100 % | 806085:2010:1 |
| `bucket` | 100 % | subordinated |
| `scenario` | 100 % | plan |
| `recovery_low` | 100 % | 0.149 |
| `recovery_high` | 100 % | 0.149 |
| `latest_in_case` | 100 % | false |
| `doc_url` | 100 % | https://www.sec.gov/Archives/edgar/data/806085/000119312511… |
| `form` | 100 % | 8-K |
| `file_type` | 100 % | EX-99.1 |
| `basis` | 100 % | plan estimate at disclosure statement |
| `impaired` | 60 % | true |
| `petition_date` | 37 % | 2015-09-11 |

### credit_events · `edgar_petition` — 540 rows

*Chapter 11 petition-date revolver balances from bankruptcy 8-Ks (Item 2.04) and first-day declarations* · segment `large_corporate` · grain `borrower` · cadence: as filed (follows edgar_events) · history: 2010

<details><summary>Source notes (module docstring)</summary>

```
Revolver balances at the chapter 11 petition date, from bankruptcy 8-Ks (Item 2.04) and first-day declarations on EDGAR.

Why: the pre-default CCF study (models/ccf.py) measures drawn amounts at the last 10-Q / 10-K before default, which misses the draws in
the final weeks before a petition. Debtors state the petition-date balances in filings the SEC already holds:
  * the Item 1.03 8-K usually carries Item 2.04 ("the filing of the Chapter 11 Cases constitutes an event of default that accelerated
    … approximately $14.3 million of outstanding principal and approximately $0.4 million of issued but undrawn letters of credit under
    the Revolving ABL Credit Agreement"), and often attaches the first-day declaration or a press release as EX-99.x;
  * later 8-Ks / 10-Qs restate "as of the Petition Date" balances.

Targets: bankruptcy episodes in `edgar_events` (first Item 1.03 filing per company, new episode after 3 years) for companies with
facility-level revolvers in `edgar_debt`. Documents: the Item 1.03 filing's main document and EX-99 exhibits (filing index), plus EDGAR
full-text search hits for "petition date" + revolving / ABL in the company's filings from 20 days before to 150 days after the petition.

Extraction (`extract_candidates`): text is split into clauses (bullets, semicolons, sentences — decimals preserved); a clause is about a
revolver when it names a revolving / ABL / asset-based / borrowing-base / reserve-based facility or line of credit and is not about DIP
or exit financing. Each dollar amount is classed as drawn (outstanding / principal / borrowings / loans), letters of credit, or
commitment / availability. Clauses that also name a term loan with a single amount are flagged `mixed` (revolver + term loan under one
credit agreement) and are not used as revolver draws. Scores: Item 2.04 section +3, "Petition Date" in the clause +2, from the
Item 1.03 filing +1. The best-scoring unmixed clause wins; unmixed revolver clauses with the same top score in the same document
(e.g. ABL and FILO tranches) are summed.

Output: credit_events, event_type `petition_debt`, one row per episode: amount = revolver drawn at petition, extra = letters of credit,
mixed flag, chosen clause, document URL, all candidates.
```

</details>

Dates: `event_date` 2010-01-06 → 2026-12-17

| column | filled | example |
|---|---|---|
| `event_id` | 100 % | petition:1004980:2019-01-14 |
| `borrower_key` | 100 % | pgecorppcgpcgpapcgpbpcgpcpcgpdpcgpepcgpg |
| `borrower_name` | 100 % | PG&E Corp  (PCG, PCG-PA, PCG-PB, PCG-PC, PCG-PD, PCG-PE, PC… |
| `event_date` | 100 % | 2019-01-14 00:00:00 |
| `event_type` | 100 % | petition_debt |
| `amount` | 16 % | 2500000.0 |
| `detail` | 17 % | As of the Petition Date, $2.5 million of the term loan was … |

Never filled: `loan_id`, `loss_amount`, `recovery_rate`, `resolution_date`

`event_type`: petition_debt (540)

`extra` JSON keys (sample of 540):

| key | filled | example |
|---|---|---|
| `cik` | 100 % | 1377630 |
| `found` | 100 % | false |
| `n_docs` | 100 % | 7 |
| `n_candidates` | 100 % | 5 |
| `candidates` | 40 % | [{"drawn": 167000000.0, "lc": 800000.0, "mixed": false, "sc… |
| `fully_drawn` | 17 % | false |
| `mixed` | 17 % | false |
| `components` | 17 % | 1 |
| `score` | 17 % | 6 |
| `doc_url` | 17 % | https://www.sec.gov/Archives/edgar/data/1483510/00011931252… |
| `lc` | 5 % | 20100000.0 |
| `commitment` | 1 % | 10000000.0 |

### credit_events · `ssbci` — 212 rows

*Treasury SSBCI 1.0 + 2.0 transaction datasets (small-business loans with loss fields)* · segment `small_business` · grain `loan` · cadence: annual (2.0 reports ~August) · history: 2011

<details><summary>Source notes (module docstring)</summary>

```
Treasury State Small Business Credit Initiative — transaction-level small-business loans and investments with loss fields.

SSBCI 1.0 (2011-2016): https://home.treasury.gov/system/files/256/SSBCI-Transactions-Dataset.csv — 21,962 rows (20,339 loans /
1,623 VC) with amount, guarantee / collateral support, NAICS, zip, revenue, FTE, lender name/type, `optional_active` and
`optional_dollars_lost`. SSBCI 2.0 (2022-2024 annual reports): https://home.treasury.gov/system/files/256/SSBCI-Capital-2022-2024-AR-Dataset.xlsx
— 11,168 rows with Loan Type, Loan Term, Interest Rate Variability, Security Type, revenue, FTE and `SSBCI Funds Lost`.
Borrower names are removed. Loans (not VC) land in `loans`; rows with a reported loss land in `credit_events` as charge_off
(loss_amount = funds lost; recovery_rate relative to the SSBCI-supported amount, a lower bound).
```

</details>

| column | filled | example |
|---|---|---|
| `event_id` | 100 % | ssbci1:CA_2011_LGP_72:charge_off |
| `loan_id` | 100 % | ssbci1:CA_2011_LGP_72 |
| `event_type` | 100 % | charge_off |
| `amount` | 100 % | 100000.0 |
| `loss_amount` | 100 % | 68414.31 |
| `recovery_rate` | 100 % | 0.3158569 |
| `detail` | 100 % | SSBCI 1.0 optional_dollars_lost; event date not reported (r… |

Never filled: `borrower_key`, `borrower_name`, `event_date`, `resolution_date`, `extra`

`event_type`: charge_off (212)

### credit_events · `courtlistener_cases` — 109 rows

*Private bankruptcy case outcomes and RECAP plan / first-day documents via the CourtListener API (budgeted)* · segment `middle_market` · grain `borrower` · cadence: daily, ~100 dockets / day within the API budget · history: 2018 · needs `COURTLISTENER_TOKEN`

<details><summary>Source notes (module docstring)</summary>

```
Private-company bankruptcy case outcomes (and any RECAP plan / first-day documents) via the CourtListener API, within a daily budget.

Needs COURTLISTENER_TOKEN (.env). The account allows 5 requests / minute, 50 / hour, 125 / day; every call goes through
`corpcredit.courtlistener.CourtListenerClient` (persistent budget, default cap 110 / day). One request per docket:
`docket-entries/?docket=<id>&page_size=100&order_by=date_filed` returns each entry's date and description with its nested RECAP
documents (short description, availability, plain_text when someone has bought the PDF into RECAP). Long dockets cost one more page
(capped at 2 pages per docket per run).

Queue (state in raw/courtlistener_cases/queue.json; processed dockets are never refetched):
  1. CourtListener dockets matched to MSLP borrowers (`mslp_match`),
  2. CourtListener business cases since 2018 joined to FJC as chapter 11 with estimated liabilities ≥ $10m (bands F+), newest first.
Each run processes the queue until the day's budget is used (BudgetExhausted) — the daily job therefore advances ~100 cases / day.

transform:
  bankruptcy_outcome (credit_events, one per docket): outcome from entry / document descriptions — plan_confirmed ('order confirming
    … plan'), sale_363 ('order approving / authorizing … sale'), converted_ch7, no_distribution ('report of no distribution', 'no
    asset'), dismissed ('order dismissing', structured dismissal) — the strongest outcome found wins (confirmed > sale > converted >
    no_distribution > dismissed); resolution_date = date of that entry; extra lists every outcome seen with dates.
  plan_recovery rows when a disclosure statement / plan is in RECAP (parsed with `edgar_plans.parse_text_document`), and
  petition_debt rows from first-day declarations (`edgar_petition.extract_candidates`).
Joint administration: subsidiary dockets often carry only the petition; the lead case holds the plan. Outcomes on a subsidiary
docket are therefore often 'unknown' — the lead docket number appears in the 'Order … Joint Administration' entry (`extra.lead_hint`).
```

</details>

Dates: `event_date` 2021-03-17 → 2026-09-29; `resolution_date` 2021-03-17 → 2026-11-20

| column | filled | example |
|---|---|---|
| `event_id` | 100 % | clcase:59742347 |
| `loan_id` | 57 % | mslp:d246d731c3eb6044 |
| `borrower_name` | 43 % | Wen Tennessee, LLC |
| `event_date` | 99 % | 2021-03-17 00:00:00 |
| `event_type` | 100 % | bankruptcy_outcome |
| `resolution_date` | 15 % | 2021-03-17 00:00:00 |
| `detail` | 100 % | no_distribution |

Never filled: `borrower_key`, `amount`, `loss_amount`, `recovery_rate`

`event_type`: bankruptcy_outcome (109)

`extra` JSON keys (sample of 109):

| key | filled | example |
|---|---|---|
| `docket` | 100 % | 68872161 |
| `why` | 100 % | mslp |
| `entries` | 100 % | 40 |
| `recap_docs_available` | 100 % | 3 |
| `url` | 100 % | https://www.courtlistener.com/docket/68872161/ |
| `lead_hint` | 16 % | 24-20337 |
| `seen` | 15 % | {"no_distribution": "2026-08-20", "dismissed": "2026-09-04"} |

### credit_events · `mslp_match` — 64 rows

Written by `corpcredit mslp-match` (models/mslp_match.py): MSLP loans matched to bankruptcy filings.

Dates: `event_date` 2021-03-17 → 2026-08-20

| column | filled | example |
|---|---|---|
| `event_id` | 100 % | mslp_bk:mslp:0629127e5f00e9e9 |
| `loan_id` | 100 % | mslp:0629127e5f00e9e9 |
| `borrower_key` | 100 % | projectkenwoodacquisition |
| `borrower_name` | 100 % | Project Kenwood Acquisition, LLC |
| `event_date` | 100 % | 2024-06-11 00:00:00 |
| `event_type` | 100 % | bankruptcy |
| `detail` | 100 % | matched filing: Project Kenwood Acquisition, LLC (deb) |

Never filled: `amount`, `loss_amount`, `recovery_rate`, `resolution_date`

`event_type`: bankruptcy (64)

`extra` JSON keys (sample of 64):

| key | filled | example |
|---|---|---|
| `score` | 100 % | 0.95 |
| `kind` | 100 % | exact |
| `src` | 100 % | courtlistener |
| `ref` | 100 % | https://www.courtlistener.com/docket/69010875/world-of-beer… |
| `court` | 100 % | flmb |
| `chapter` | 100 % | 11 |
| `liabilities_band` | 100 % | F |
| `disposition` | 100 % | discharge_not_applicable |

## ratings

Rating actions (agency, obligor / instrument, date, rating, common 1–21 scale in rating_num).

### ratings · `rating_history` — 880,831 rows

*Rule 17g-7 rating action histories (ROCR XBRL): Egan-Jones obligor and instrument ratings 2011+, one-year transition matrix* · segment `reference` · grain `borrower` · cadence: daily (agency files); actions published with a 12-month lag · history: 2011

<details><summary>Source notes (module docstring)</summary>

```
Rating action histories published under SEC Rule 17g-7(b) (ROCR XBRL), starting with Egan-Jones (open download).

https://17g7-xbrl.egan-jones.com/download-xbrl returns one zip (~13 MB) of per-entity XBRL files in the SEC ROCR 2015 taxonomy
(namespace http://xbrl.sec.gov/ratings/2015-03-31): `<NAME>-OBLIGOR.xml` (r:OD: OBNAME, OI id, OSC sector; r:ORD actions) and
`<NAME>-ISSUER.xml` (r:ISD: ISSNAME; r:IND instruments with CUSIP / INSTNAME; r:INRD actions). Each action: R rating, RAD date, RAC
action class (NW new, UP upgrade, DG downgrade, WO / WD withdrawn, WE / HS other), OAN 'Affirm', WST outlook / watch, RTT Long- / Short-term.
Rule 17g-7 publishes actions 12 months after they occur, so the history ends a year before the file date. Terms: internal use only —
the data stays under data/ (git-ignored) and is not redistributed. Moody's / S&P / Fitch / DBRS publish the same taxonomy behind a free
login (headless browser needed); KBRA via a signed page link. Add them as further entries in AGENCIES.

Output:
  ratings           every long-term action (obligor ratings rating_type 'issuer'; instrument ratings 'instrument' with CUSIP),
                    rating_num on the common 1..21 scale (schema.rating_to_num), action new / upgrade / downgrade / affirm / withdraw / default.
  reference_tables  one-year cohort transition matrix from obligor histories (annual cohorts starting each 1 January 2012..; rating at the
                    cohort date = latest action on or before it; end state = latest action within 12 months, 'D' if any default rating
                    (D / SD / RD) occurred, 'NR' if withdrawn; 'D' also when a bankruptcy filing matched on the normalised name falls in the year, because Egan-Jones
                    withdraws rather than downgrading to D after a filing): table_kind transition_1y, publisher egan_jones, universe egan_jones_corporate,
                    from / to on the letter scale without modifiers (AAA AA A BBB BB B CCC), value = share of the cohort, n_obs = cohort count.
```

</details>

Dates: `rating_date` 2011-01-10 → 2025-12-14

| column | filled | example |
|---|---|---|
| `rating_id` | 100 % | egan_jones:instrument:06environmentalllc:96810@AA4:2022-09-… |
| `agency` | 100 % | egan_jones |
| `obligor_key` | 100 % | 06environmentalllc |
| `obligor_name` | 100 % | 06 ENVIRONMENTAL, LLC |
| `instrument_id` | 89 % | 96810@AA4 |
| `rating_type` | 100 % | instrument |
| `rating_date` | 100 % | 2022-09-28 00:00:00 |
| `rating` | 100 % | BB |
| `rating_num` | 96 % | 12.0 |
| `action` | 100 % | new |
| `sector` | 100 % | Corporate |

`agency`: egan_jones (880,831)
`rating_type`: instrument (782,580), issuer (98,251)
`action`: affirm (682,137), new (55,541), upgrade (53,600), downgrade (48,812), withdraw (22,159), we (16,587), hs (1,288), default (707)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `agency_id` | 100 % | HRS |
| `instrument_name` | 89 % | ALABAMA POWER CO CUM PFD $100 PAR |
| `rac` | 23 % | WO |
| `outlook` | 11 % | Positive |

## bank_quarter

Bank × quarter regulatory metrics (long format: metric, value).

### bank_quarter · `fdic` — 18,625,758 rows

*FDIC BankFind: bank x quarter C&I loans, charge-offs, recoveries, past due, nonaccrual (1984+)* · segment `bank_ci` · grain `bank_quarter` · cadence: quarterly (~60 days after quarter end) · history: 1984Q1

<details><summary>Source notes (module docstring)</summary>

```
FDIC BankFind `financials` API — bank × quarter C&I loan performance from 1984Q1.

https://api.fdic.gov/banks/docs . No key. Fields (all $000; flows are YEAR-TO-DATE in call reports):
LNCI C&I loans, DRCI charge-offs, CRCI recoveries, NTCI net charge-offs, P3CI 30-89 dpd, P9CI 90+ dpd,
NACI nonaccrual, plus ASSET, LNLSNET, NTLNLS, ELNATR (provisions) for context. One request per quarter
(paged by 10,000); quarters older than 15 months are treated as immutable. Lands in `bank_quarter` long
format; the derived view `bank_ci_quarterly` de-cumulates YTD flows and computes rates, and `ci_aggregate`
sums the industry so it can be checked against FRED CORBLACBS / DRBLACBS.
```

</details>

Dates: `period` 1984-03-31 → 2026-06-30

| column | filled | example |
|---|---|---|
| `bank_id` | 100 % | 10002 |
| `bank_name` | 100 % | FIRST W VA BANK NA WARWOOD |
| `period` | 100 % | 1984-03-31 00:00:00 |
| `metric` | 100 % | assets |
| `value` | 100 % | 27693.0 |
| `units` | 100 % | $000 |

Never filled: `extra`

`metric`: assets (1,682,738), loans_gross (1,682,737), loans_net (1,682,737), ci_loans (1,682,737), provision_ytd (1,639,561), net_chargeoff_total_ytd (1,602,809), ci_chargeoff_ytd (1,601,061), ci_net_chargeoff_ytd (1,601,061), ci_recovery_ytd (1,601,061), ci_pd90 (1,601,057), ci_nonaccrual (1,539,318), ci_pd30_89 (708,881)
`units`: $000 (18,625,758)

## reference_tables

Published or fitted calibration tables: transitions, default curves, recoveries, stress anchors, firm exit rates, fitted parameters. Filter on table_kind and universe.

### reference_tables · `nrsro_ex1` — 25,273 rows

*Form NRSRO Exhibit 1: agency-official 1/3/10-year transition + default matrices (Moody's, S&P, Fitch)* · segment `reference` · grain `reference_table` · cadence: annual (March) · history: cohorts from 2015-12-31 (10-year) in the 2026 edition; add older filings to FILINGS

<details><summary>Source notes (module docstring)</summary>

```
Form NRSRO Exhibit 1 — official 1-/3-/10-year transition and default matrices every rating agency files each March.

EDGAR form type NRSRO-CE, exhibit "EX-99.E1". Moody's (CIK 1698547), S&P (1650548), Fitch (1652282) et al.
Each PDF holds, per asset class (Financial Institutions, Insurance, Corporate Issuers, RMBS, CMBS, CLO, other
ABS, sovereigns...), three matrices: cohort as of 12/31/Y-h -> ratings as of 12/31/Y, plus Default / Paid Off /
Withdrawn (other) columns and the number of ratings outstanding. Point-in-time cohorts, not long-run averages.

Parsing: pdfplumber words with x-positions. The header row that lists the rating symbols fixes the column
centres; every percentage on a data row is snapped to the nearest centre (S&P and Fitch print blanks for zeros,
so plain text splitting cannot recover the columns; Moody's prints every cell). Lands in `reference_tables`
with table_kind transition_{h}y_cohort, universe per asset class, value in percent, n_obs = ratings outstanding.
```

</details>

| column | filled | example |
|---|---|---|
| `ref_id` | 100 % | ex1:fitch:2026:d_vi_other_asset_backed_securities_other_abs… |
| `publisher` | 100 % | fitch |
| `edition` | 100 % | Form NRSRO Exhibit 1 2026 (cohorts through 2025-12-31) |
| `table_kind` | 100 % | transition_1y_cohort |
| `universe` | 100 % | abs_other |
| `period` | 100 % | 2024-12-31 to 2025-12-31 |
| `from_rating` | 100 % | A |
| `to_rating` | 100 % | A |
| `horizon_years` | 100 % | 1.0 |
| `value` | 100 % | 75.4 |
| `n_obs` | 100 % | 512.0 |

Never filled: `value_sd`

`publisher`: moodys (17,544), sp (4,230), fitch (3,499)
`table_kind`: transition_3y_cohort (8,673), transition_10y_cohort (8,614), transition_1y_cohort (7,986)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `asset_class` | 100 % | Insurance Companies |

| table_kind | universe | rows |
|---|---|---|
| `transition_10y_cohort` | `government` | 2,060 |
| `transition_3y_cohort` | `government` | 1,993 |
| `transition_1y_cohort` | `government` | 1,788 |
| `transition_10y_cohort` | `rmbs` | 1,058 |
| `transition_3y_cohort` | `rmbs` | 997 |
| `transition_3y_cohort` | `abs_other` | 971 |
| `transition_10y_cohort` | `abs_other` | 906 |
| `transition_1y_cohort` | `abs_other` | 905 |
| `transition_3y_cohort` | `cmbs` | 894 |
| `transition_1y_cohort` | `rmbs` | 883 |
| `transition_10y_cohort` | `corporate_issuers` | 811 |
| `transition_1y_cohort` | `cmbs` | 810 |
| `transition_3y_cohort` | `corporate_issuers` | 807 |
| `transition_10y_cohort` | `cmbs` | 806 |
| `transition_10y_cohort` | `financial_institutions` | 753 |
| `transition_1y_cohort` | `corporate_issuers` | 731 |
| `transition_3y_cohort` | `financial_institutions` | 678 |
| `transition_1y_cohort` | `clo` | 661 |
| `transition_3y_cohort` | `clo` | 660 |
| `transition_1y_cohort` | `financial_institutions` | 598 |
| `transition_10y_cohort` | `insurance` | 573 |
| `transition_3y_cohort` | `insurance` | 573 |
| `transition_10y_cohort` | `clo` | 538 |
| `transition_1y_cohort` | `insurance` | 528 |
| `transition_10y_cohort` | `other_sfps` | 504 |
| `transition_1y_cohort` | `other_sfps` | 504 |
| `transition_3y_cohort` | `other_sfps` | 504 |
| `transition_3y_cohort` | `cdos` | 504 |
| `transition_10y_cohort` | `cdos` | 504 |
| `transition_1y_cohort` | `cdos` | 504 |
| `transition_3y_cohort` | `d_iv_collateralized_debt_obligations_cdo` | 71 |
| `transition_10y_cohort` | `d_iv_collateralized_debt_obligations_cdo` | 62 |
| `transition_1y_cohort` | `d_iv_collateralized_debt_obligations_cdo` | 61 |
| `transition_10y_cohort` | `d_vii_other_structured_finance_products_` | 39 |
| `transition_3y_cohort` | `d_vii_other_structured_finance_products_` | 21 |
| `transition_1y_cohort` | `d_vii_other_structured_finance_products_` | 13 |

### reference_tables · `dfast` — 5,353 rows

*Fed supervisory stress tests: bank loss rates by portfolio (2013+), scenario paths, corporate modeled loss rates, hypothetical portfolios* · segment `bank_ci` · grain `reference_table` · cadence: annual (scenarios Feb, results / methodology June) · history: 2013

<details><summary>Source notes (module docstring)</summary>

```
Federal Reserve supervisory stress tests (DFAST): bank loss rates, scenario paths, modeled loss rates, hypothetical corporate portfolios.

Replaces the hand-keyed DFAST rows in reference/parameters.json.
  results    https://www.federalreserve.gov/supervisionreg/files/public_results_DFAST_<Y>.csv — the latest file carries every exercise
             since DFAST 2013: bank × exercise × scenario projected 9-quarter loan loss rates by portfolio (C&I, CRE, first mortgage,
             card, other consumer, other, total) plus capital ratios.
  scenarios  linked from https://www.federalreserve.gov/supervisionreg/dfa-stress-tests-<Y>.htm : `<Y>_Final_Supervisory_{Baseline,
             Adverse,Severely_Adverse}_Domestic.csv` (quarterly macro paths: GDP, unemployment, BBB yield, VIX, CRE / house prices …).
  modeled loss rates
             https://www.federalreserve.gov/publications/<Y>-june-supervisory-stress-test-methodology-modeled-loss-rates.htm : loan-level
             loss-rate distribution (25th / median / 75th, portfolio average) for corporate segments sector × secured × IG/NIG, and the
             loss rates of three hypothetical corporate portfolios published as loan-level CSVs (`corporate-{low,typical,high}-risk-<Y>.csv`,
             200 loans each: rating, facility type, lien, NAICS-2, committed / utilised exposure, rate, term). The portfolios let the
             engine be run on the Fed's own book and compared with the Fed's number (`corpcredit calibrate`).

Output (all `reference_tables` unless noted):
  stress_anchor        universe `dfast_bank_<portfolio>`, from_rating = scenario: aggregate loss rate (value), cross-bank p10 / median /
                       p90 / min / max and n banks in extra; period = exercise ("DFAST 2026"). Per-bank rows under universe `dfast_bank:<rssd>`.
  modeled_loss_rate    universe `y14_corporate`, from_rating = segment (e.g. nonfinancial_secured_nig): value = portfolio-level average,
                       p25 / median / p75 in extra; from_rating `portfolio_<risk>` for the hypothetical portfolios.
  macro_series         series_id `dfast<Y>_<scenario>:<variable>`, quarterly paths.
Loss rates are 9-quarter cumulative losses as a percentage of average loan balances (results) or of initial utilised exposure (modeled).
```

</details>

| column | filled | example |
|---|---|---|
| `ref_id` | 100 % | dfast:stress_anchor:dfast_bank_total:2022 Stress Test:super… |
| `publisher` | 100 % | fed |
| `edition` | 100 % | 2022 Stress Test |
| `table_kind` | 100 % | stress_anchor |
| `universe` | 100 % | dfast_bank_total |
| `period` | 100 % | 2022 Stress Test |
| `from_rating` | 100 % | supervisory_severely_adverse |
| `value` | 100 % | 6.4 |
| `n_obs` | 3 % | 33.0 |

Never filled: `to_rating`, `horizon_years`, `value_sd`

`publisher`: fed (5,353)
`table_kind`: stress_anchor (5,320), modeled_loss_rate (33)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `bank` | 96 % | Santander Holdings USA, Inc. |
| `loss_amt` | 96 % | 0.2 |
| `units` | 4 % | % of average loans, 9 quarters |
| `median` | 4 % | 6.1 |
| `aggregate` | 3 % | 5.7 |
| `p10` | 3 % | 2.2600000000000002 |
| `p90` | 3 % | 12.520000000000001 |
| `min` | 3 % | 0.6 |
| `max` | 3 % | 16.5 |
| `scenario` | 3 % | Supervisory Severely Adverse |
| `p25` | 0 % | 0.5 |
| `p75` | 0 % | 1.5 |
| `basis` | 0 % | loan-level loss rate distribution; value = portfolio-level … |
| `portfolio_csv` | 0 % | corporate-high-risk-2025.csv |

| table_kind | universe | rows |
|---|---|---|
| `stress_anchor` | `dfast_bank:2162966.0` | 176 |
| `stress_anchor` | `dfast_bank:1069778.0` | 176 |
| `stress_anchor` | `dfast_bank:2277860.0` | 176 |
| `stress_anchor` | `dfast_bank:3587146.0` | 176 |
| `stress_anchor` | `dfast_bank:1039502.0` | 176 |
| `stress_anchor` | `dfast_bank:1073757.0` | 176 |
| `stress_anchor` | `dfast_bank:1119794.0` | 176 |
| `stress_anchor` | `dfast_bank:1111435.0` | 176 |
| `stress_anchor` | `dfast_bank:1120754.0` | 176 |
| `stress_anchor` | `dfast_bank:2380443.0` | 176 |
| `stress_anchor` | `dfast_bank:1951350.0` | 176 |
| `stress_anchor` | `dfast_bank:1199611.0` | 168 |
| `stress_anchor` | `dfast_bank:1074156.0` | 160 |
| `stress_anchor` | `dfast_bank:3232316.0` | 152 |
| `stress_anchor` | `dfast_bank:1245415.0` | 152 |
| `stress_anchor` | `dfast_bank:3242838.0` | 144 |
| `stress_anchor` | `dfast_bank:1037003.0` | 144 |
| `stress_anchor` | `dfast_bank:1275216.0` | 144 |
| `stress_anchor` | `dfast_bank:3606542.0` | 136 |
| `stress_anchor` | `dfast_bank:1132449.0` | 136 |
| `stress_anchor` | `dfast_bank:1068025.0` | 136 |
| `stress_anchor` | `dfast_bank:1562859.0` | 136 |
| `stress_anchor` | `dfast_bank:1070345.0` | 136 |
| `stress_anchor` | `dfast_bank:1068191.0` | 128 |
| `stress_anchor` | `dfast_bank:3981856.0` | 128 |
| `stress_anchor` | `dfast_bank:3846375.0` | 120 |
| `stress_anchor` | `dfast_bank:1378434.0` | 112 |
| `stress_anchor` | `dfast_bank:2816906.0` | 104 |
| `stress_anchor` | `dfast_bank:5006575.0` | 104 |
| `stress_anchor` | `dfast_bank:4846998.0` | 104 |
| `stress_anchor` | `dfast_bank:1131787.0` | 88 |
| `stress_anchor` | `dfast_bank:1078529.0` | 80 |
| `stress_anchor` | `dfast_bank:1574834.0` | 80 |
| `stress_anchor` | `dfast_bank:5280254.0` | 72 |
| `stress_anchor` | `dfast_bank:1199844.0` | 64 |
| `stress_anchor` | `dfast_bank:1027004.0` | 64 |
| `stress_anchor` | `dfast_bank:1032473.0` | 48 |
| `stress_anchor` | `dfast_bank:1575569.0` | 48 |
| `stress_anchor` | `dfast_bank:1026632.0` | 40 |
| `modeled_loss_rate` | `y14_corporate` | 33 |

### reference_tables · `census_bds` — 190 rows

*Census Business Dynamics Statistics: employer-firm death rates by sector × size and sector × age, 1978+ (private-firm default proxy)* · segment `small_business` · grain `series` · cadence: annual (new vintage each autumn) · history: 1978

<details><summary>Source notes (module docstring)</summary>

```
Census Business Dynamics Statistics (BDS): employer-firm death rates by sector × firm size and sector × firm age, 1978+.

https://www.census.gov/data/datasets/time-series/econ/bds/bds-datasets.html lists bulk CSVs
`https://www2.census.gov/programs-surveys/bds/tables/time-series/<vintage>/bds<vintage>_sec_fz.csv` (2-digit NAICS sector × firm size)
and `..._sec_fa.csv` (sector × firm age). The Census API (api.census.gov/data/timeseries/bds) now requires a key, the CSVs do not.
Columns used: year, sector, fsize / fage, firms, firmdeath_firms (firms that exited in the 12 months to March of `year`).

death rate = firmdeath_firms(t) / firms(t−1) — the stock of firms at risk at the start of the window (first year: / (firms + deaths)).
A firm death is the exit of every establishment of the firm: voluntary closures and sales as well as failures, so this is an upper-bound
proxy for private-firm default, most informative for small firms (sizes a–d) and young firms where SBA-style lending sits.

Output: macro_series `bds:death_rate:sector=<s>:fsize=<code>` and `...:fage=<code>` (annual, percent); reference_tables
table_kind `firm_exit_rate`, universe `us_employer_firms`, from_rating '<sector>|<fsize>' with value = 1979–latest mean, extra = latest,
2009 and 2020 values, so the engine's small-business segment can use a sector × size PD prior.
```

</details>

| column | filled | example |
|---|---|---|
| `ref_id` | 100 % | bds:firm_exit_rate:11/a |
| `publisher` | 100 % | census_bds |
| `edition` | 100 % | bds2023_sec_fz |
| `table_kind` | 100 % | firm_exit_rate |
| `universe` | 100 % | us_employer_firms |
| `period` | 100 % | 1979-2023 |
| `from_rating` | 100 % | 11/a |
| `horizon_years` | 100 % | 1.0 |
| `value` | 100 % | 0.1426100997783652 |
| `value_sd` | 100 % | 0.025294383936771324 |
| `n_obs` | 100 % | 45.0 |

Never filled: `to_rating`

`publisher`: census_bds (190)
`table_kind`: firm_exit_rate (190)

`extra` JSON keys (sample of 190):

| key | filled | example |
|---|---|---|
| `size` | 100 % | g) 1000 to 2499 |
| `latest` | 100 % | 0.0 |
| `y2009` | 100 % | NaN |
| `y2020` | 100 % | NaN |
| `basis` | 100 % | firm deaths / prior-year firms; includes voluntary exits |

| table_kind | universe | rows |
|---|---|---|
| `firm_exit_rate` | `us_employer_firms` | 190 |

### reference_tables · `refs` — 155 rows

*Published calibration anchors (S&P/Moody's/Basel/Fed/academic) keyed into reference_tables* · segment `reference` · grain `reference_table` · cadence: manual (annual studies each spring) · history: 1981 (S&P), 1983 (Moody's)

<details><summary>Source notes (module docstring)</summary>

```
Published reference parameters -> reference_tables.

Reads src/corpcredit/reference/parameters.json (hand-keyed from the studies catalogued in
docs/research/calibration_parameters.md) and flattens it into one long table so every default the
models use can be queried with its publisher, edition, universe and sample window. No network.
```

</details>

| column | filled | example |
|---|---|---|
| `ref_id` | 100 % | transition_1y:sp:0 |
| `publisher` | 100 % | sp |
| `edition` | 100 % | 2024 Annual Global Corporate Default and Rating Transition … |
| `table_kind` | 100 % | transition_1y |
| `universe` | 100 % | global_corp |
| `period` | 100 % | 1981-2024 |
| `from_rating` | 84 % | AAA |
| `to_rating` | 79 % | AAA |
| `horizon_years` | 59 % | 1.0 |
| `value` | 89 % | 87.28 |
| `value_sd` | 10 % | 0.76 |
| `n_obs` | 6 % | 93.0 |

`publisher`: sp (96), moodys (15), creditmetrics (6), kbra (6), snc (5), fitch (5), fed (3), basel (2), altman (1), paper:abrs2005 (1), paper:frye_jacobs2012 (1), moodys_analytics (1), eba (1), judgement (1), paper:jimenez_lopez_saurina2009 (1), cliffwater (1), paper:jacobs2010 (1), paper:asarnow_marker1995 (1), paper:duellmann_koziol2013 (1), paper:araten_jacobs2001 (1), proskauer (1), paper:frye2000 (1), paper:lopez2004 (1), pitchbook_lcd (1), paper:duellmann_scheule2003 (1) …
`table_kind`: transition_1y (63), recovery (30), cum_default (29), default_rate_headline (9), stress_anchor (8), ead_ccf (5), correlation (5), pd_lgd_link (4), prepayment (2)

`extra` JSON keys (sample of 59):

| key | filled | example |
|---|---|---|
| `basis` | 51 % | ultimate_discounted |
| `note` | 17 % | peaks at price 99-100.5 |
| `n_obs` | 15 % | 496 |
| `value` | 12 % | 4.0 |
| `units` | 10 % | fraction |
| `leq_avg` | 7 % | 39 |
| `extra` | 7 % | {"B_max_annual": 13.84, "SG_2024": 3.94, "US_SG_2024": 5.1} |
| `workout_months` | 5 % | 15 |
| `range` | 5 % | [0.003, 0.017] |
| `cpr_pct` | 3 % | {"ttm_2023_09": 15.8, "2025": 20.7} |
| `long_run` | 3 % | {"cov_lite": 64, "covenanted": 75} |
| `formula` | 3 % | R = 0.12*w + 0.24*(1-w), w = (1-exp(-50*PD))/(1-exp(-50)); … |
| `leq_by_horizon` | 2 % | {"1y": 33, "4y": 48} |
| `leq_by_rating` | 2 % | {"BBB": 76, "D": 22} |
| `value_incl_pik_amendments` | 2 % | 5.8 |
| `value_notional` | 2 % | 2.1 |
| `beta_support` | 2 % | [0, 120] |
| `loan_only_structure_enterprise_lgd` | 2 % | 35 |
| `by_assets_usd` | 2 % | {"le_20m": 0.1, "20_100m": 0.15, "100_300m": 0.175, "300m_1… |
| `us_avg` | 2 % | 0.1625 |
| `world_avg` | 2 % | 0.1125 |
| `downturn_add_on_pp` | 2 % | 15 |
| `cap` | 2 % | 105 |
| `prior` | 2 % | {"2024": 8.1, "2023": 3.6} |
| `ttm` | 2 % | 54.7 |
| `linear` | 2 % | {"intercept": 0.509, "slope": -2.61, "r2": 0.51} |
| `log` | 2 % | {"intercept": -1.983, "slope": -0.293, "r2": 0.65} |
| `realized_loss_pa` | 2 % | 1.0 |
| `ttm_2025q2` | 2 % | 0.75 |
| `examples` | 2 % | {"pd_1pct": 0.193, "pd_3pct": 0.147, "pd_3pct_S20m": 0.12, … |
| `lower_mm` | 2 % | 5.8 |
| `downgrade_rate` | 2 % | 15 |
| `series` | 2 % | {"2025Q3": 1.84, "2025Q4": 2.46, "2026Q1": 2.73, "2026Q3": … |
| `leq_1y_pre_default` | 2 % | 48 |
| `usage_decay_per_year_pct` | 2 % | 10 |
| `ccf_commitments` | 2 % | 40 |
| `ccf_unconditionally_cancellable` | 2 % | 10 |
| `recovery` | 2 % | 65.67 |
| `k_typical` | 2 % | [0.2, 0.9] |
| `value_ex_de` | 2 % | 2.1 |

| table_kind | universe | rows |
|---|---|---|
| `transition_1y` | `global_corp` | 63 |
| `cum_default` | `global_corp` | 29 |
| `recovery` | `us_corp` | 11 |
| `recovery` | `us_bonds` | 5 |
| `stress_anchor` | `syndicated_ge_100m` | 5 |
| `recovery` | `direct_lending` | 4 |
| `recovery` | `us_first_lien_loans` | 3 |
| `stress_anchor` | `bank_ci_loans` | 3 |
| `recovery` | `us_nonfin_defaults` | 3 |
| `default_rate_headline` | `middle_market` | 3 |
| `recovery` | `us_revolvers` | 3 |
| `default_rate_headline` | `private_credit` | 2 |
| `recovery` | `us_loans` | 1 |
| `default_rate_headline` | `private_credit_credit_estimates` | 1 |
| `default_rate_headline` | `us_hy_bonds_loans` | 1 |
| `default_rate_headline` | `bsl` | 1 |
| `correlation` | `equity_index_based` | 1 |
| `default_rate_headline` | `private_credit_pmr` | 1 |
| `ead_ccf` | `standardised_firb` | 1 |
| `correlation` | `corporate` | 1 |
| `pd_lgd_link` | `us_hy_bonds` | 1 |
| `prepayment` | `middle_market` | 1 |
| `correlation` | `german_sme` | 1 |
| `prepayment` | `bsl` | 1 |
| `ead_ccf` | `us_corp_revolvers` | 1 |
| `correlation` | `german_corp` | 1 |
| `pd_lgd_link` | `moodys_bonds` | 1 |
| `pd_lgd_link` | `irb` | 1 |
| `ead_ccf` | `us_large_corp_revolvers` | 1 |
| `correlation` | `us_corp_kmv` | 1 |
| `ead_ccf` | `us_corp` | 1 |
| `ead_ccf` | `spanish_credit_register` | 1 |
| `pd_lgd_link` | `generic` | 1 |

### reference_tables · `corpcredit_fit` — 126 rows

Fitted by `corpcredit distributions` (models/distributions.py `to_reference_rows`).

| column | filled | example |
|---|---|---|
| `ref_id` | 100 % | fit:lgd_mixture:small_business:p_near_full_recovery |
| `publisher` | 100 % | corpcredit_fit |
| `edition` | 100 % | fitted on loaded panels 2026-12-18 |
| `table_kind` | 100 % | lgd_mixture |
| `universe` | 100 % | small_business |
| `period` | 100 % |  |
| `from_rating` | 100 % | p_near_full_recovery |
| `value` | 100 % | 0.010301356670434799 |
| `value_sd` | 2 % | 0.26255224221960705 |
| `n_obs` | 91 % | 218930.0 |

Never filled: `to_rating`, `horizon_years`

`publisher`: corpcredit_fit (126)
`table_kind`: pd_24m_by_industry (28), pd_annualised_by_leverage_coverage (27), pd_5y_by_naics2 (21), pd_24m_by_leverage (10), seasoning (8), pd_by_spread (6), pd_5y_by_amount (6), pd_by_price (5), covenant_level (4), ead_ccf (4), lgd_mixture (4), systematic_factor (3)

`extra` JSON keys (sample of 126):

| key | filled | example |
|---|---|---|
| `basis` | 6 % | edgar_covenants; mean of the last 3 years with >= 50 agreem… |
| `years` | 3 % | [2024, 2025, 2026] |
| `pooled` | 3 % | 0.005321683684162542 |
| `median` | 3 % | 0.0 |
| `p75` | 3 % | 0.06515637664364612 |
| `p90` | 3 % | 0.3911579384031705 |
| `ci` | 3 % | {"mean_trunc01_90": [0.10019554687185697, 0.109182173451370… |
| `beta_a` | 2 % | 1.2946004480002844 |
| `beta_b` | 2 % | 0.4343991489376241 |

| table_kind | universe | rows |
|---|---|---|
| `pd_24m_by_industry` | `public_company` | 28 |
| `pd_annualised_by_leverage_coverage` | `public_company` | 27 |
| `pd_5y_by_naics2` | `small_business` | 21 |
| `pd_24m_by_leverage` | `public_company` | 10 |
| `seasoning` | `small_business` | 8 |
| `pd_5y_by_amount` | `small_business` | 6 |
| `pd_by_spread` | `bsl` | 6 |
| `pd_by_price` | `bsl` | 5 |
| `covenant_level` | `public_credit_agreements` | 4 |
| `ead_ccf` | `public_revolver_12m_cohort` | 4 |
| `systematic_factor` | `us_ci` | 3 |
| `lgd_mixture` | `small_business` | 3 |
| `lgd_mixture` | `bsl_price_at_flag` | 1 |

### reference_tables · `rating_history` — 44 rows

*Rule 17g-7 rating action histories (ROCR XBRL): Egan-Jones obligor and instrument ratings 2011+, one-year transition matrix* · segment `reference` · grain `borrower` · cadence: daily (agency files); actions published with a 12-month lag · history: 2011

<details><summary>Source notes (module docstring)</summary>

```
Rating action histories published under SEC Rule 17g-7(b) (ROCR XBRL), starting with Egan-Jones (open download).

https://17g7-xbrl.egan-jones.com/download-xbrl returns one zip (~13 MB) of per-entity XBRL files in the SEC ROCR 2015 taxonomy
(namespace http://xbrl.sec.gov/ratings/2015-03-31): `<NAME>-OBLIGOR.xml` (r:OD: OBNAME, OI id, OSC sector; r:ORD actions) and
`<NAME>-ISSUER.xml` (r:ISD: ISSNAME; r:IND instruments with CUSIP / INSTNAME; r:INRD actions). Each action: R rating, RAD date, RAC
action class (NW new, UP upgrade, DG downgrade, WO / WD withdrawn, WE / HS other), OAN 'Affirm', WST outlook / watch, RTT Long- / Short-term.
Rule 17g-7 publishes actions 12 months after they occur, so the history ends a year before the file date. Terms: internal use only —
the data stays under data/ (git-ignored) and is not redistributed. Moody's / S&P / Fitch / DBRS publish the same taxonomy behind a free
login (headless browser needed); KBRA via a signed page link. Add them as further entries in AGENCIES.

Output:
  ratings           every long-term action (obligor ratings rating_type 'issuer'; instrument ratings 'instrument' with CUSIP),
                    rating_num on the common 1..21 scale (schema.rating_to_num), action new / upgrade / downgrade / affirm / withdraw / default.
  reference_tables  one-year cohort transition matrix from obligor histories (annual cohorts starting each 1 January 2012..; rating at the
                    cohort date = latest action on or before it; end state = latest action within 12 months, 'D' if any default rating
                    (D / SD / RD) occurred, 'NR' if withdrawn; 'D' also when a bankruptcy filing matched on the normalised name falls in the year, because Egan-Jones
                    withdraws rather than downgrading to D after a filing): table_kind transition_1y, publisher egan_jones, universe egan_jones_corporate,
                    from / to on the letter scale without modifiers (AAA AA A BBB BB B CCC), value = share of the cohort, n_obs = cohort count.
```

</details>

| column | filled | example |
|---|---|---|
| `ref_id` | 100 % | egan_jones:transition_1y:A:A |
| `publisher` | 100 % | egan_jones |
| `edition` | 100 % | 17g-7 file, actions to 2025-12-14 |
| `table_kind` | 100 % | transition_1y |
| `universe` | 100 % | egan_jones_corporate |
| `period` | 100 % | 2012-2025 |
| `from_rating` | 100 % | A |
| `to_rating` | 100 % | A |
| `horizon_years` | 100 % | 1.0 |
| `value` | 100 % | 0.8202662721893491 |
| `n_obs` | 100 % | 6760.0 |

Never filled: `value_sd`

`publisher`: egan_jones (44)
`table_kind`: transition_1y (44)

`extra` JSON keys (sample of 44):

| key | filled | example |
|---|---|---|
| `method` | 100 % | annual cohorts from 1 January; NR = withdrawn; D = a defaul… |

| table_kind | universe | rows |
|---|---|---|
| `transition_1y` | `egan_jones_corporate` | 44 |

### reference_tables · `edgar_plans` — 14 rows

*Chapter 11 disclosure statements on EDGAR: class-level estimated plan recoveries (LGD), 2001+* · segment `large_corporate` · grain `loan` · cadence: as filed; search refreshed monthly · history: 2001

<details><summary>Source notes (module docstring)</summary>

```
Chapter 11 plan recoveries from disclosure statements filed on EDGAR (class-level estimated recovery %, a free LGD source).

The claims-agent sites (Kroll, Stretto, Verita, Angeion) sit behind Cloudflare / reCAPTCHA, so this source uses the copies public
debtors file with the SEC: disclosure statements and plan summaries attached to 8-Ks (EX-99.x, EX-2.x) and to T-3 exchange-offer
filings (EX-99.T3E). EDGAR full-text search finds them:
  https://efts.sec.gov/LATEST/search-index?q="disclosure statement" "projected recovery"&forms=8-K,T-3&dateRange=custom&startdt=2001-01-01&enddt=…
Each exhibit is downloaded once (immutable) and its summary table ("Class | Claim / Interest | Impairment | Estimated Allowed Claims |
Estimated Recovery") parsed: cells are laid out on a column grid (EDGAR HTML splits `$`, number and `%` into separate cells), header rows
are mapped to roles by keyword, and each row starting with a class designation becomes one record; continuation rows are folded in.
Tables in liquidation analyses (hypothetical chapter 7 recoveries) are kept but flagged `scenario = chapter7`.

Output:
  credit_events     one row per (document, class): event_type `plan_recovery`, recovery_rate = midpoint of the estimated range,
                    amount = estimated allowed claims, detail = class + description, extra = range, impairment, claim bucket, doc URL.
                    Bankruptcy counts come from `edgar_events` (event_type `bankruptcy`); this source never adds to them.
  reference_tables  recovery by claim bucket (first lien, second lien, unsecured notes, general unsecured …): mean / sd / n of the
                    latest plan estimate per case, publisher `edgar_ds`.
Limits: public / SEC-reporting debtors only; recoveries are the debtor's plan estimates at solicitation, not realised outcomes.
```

</details>

| column | filled | example |
|---|---|---|
| `ref_id` | 100 % | edgar_ds:recovery:abl_revolver |
| `publisher` | 100 % | edgar_ds |
| `edition` | 100 % | 2026-12-18 |
| `table_kind` | 100 % | recovery |
| `universe` | 100 % | us_public_ch11_plan_estimates |
| `period` | 100 % | 2001-2026 |
| `from_rating` | 100 % | abl_revolver |
| `value` | 100 % | 0.9308942307692306 |
| `value_sd` | 100 % | 0.18810890692730267 |
| `n_obs` | 100 % | 26.0 |

Never filled: `to_rating`, `horizon_years`

`publisher`: edgar_ds (14)
`table_kind`: recovery (14)

`extra` JSON keys (sample of 14):

| key | filled | example |
|---|---|---|
| `median` | 100 % | 1.0 |
| `p25` | 100 % | 0.61875 |
| `p75` | 100 % | 1.0 |
| `share_zero` | 100 % | 0.010101010101010102 |
| `share_full` | 100 % | 0.5858585858585859 |
| `basis` | 100 % | plan estimate, latest disclosure statement per case, claim-… |

| table_kind | universe | rows |
|---|---|---|
| `recovery` | `us_public_ch11_plan_estimates` | 14 |

### reference_tables · `mslp` — 13 rows

*Fed Main Street Lending Program: 1,835-loan 2020 tape + MS Facilities LLC charge-off anchors* · segment `middle_market` · grain `loan` · cadence: static (tape final 2021-04); LLC statements annual · history: 2020

<details><summary>Source notes (module docstring)</summary>

```
Federal Reserve Main Street Lending Program — the 1,835-loan transaction tape (2020 originations) plus facility-level
performance from the MS Facilities 2020 LLC audited statements.

Tape: https://www.federalreserve.gov/publications/files/mslp-transaction-specific-disclosures-04-12-21.xlsx (final; the Board
stopped transaction-level disclosure after April 2021). Fields: facility (MSNLF / MSPLF / MSELF / NONLF), lender, borrower name
and city/state, origination and participation dates, loan principal, participation principal, maturity, rate, fee.
Performance was never published per loan; the LLC statements give cumulative charge-offs and the allowance by facility. Those
anchors are keyed into reference_tables (stress_anchor) here so the cohort's ~7-8 % cumulative loss can be used as a mid-market
2020-vintage check. Borrower names are real, so this tape can be matched to bankruptcy / UCC / WARN events downstream.
```

</details>

| column | filled | example |
|---|---|---|
| `ref_id` | 100 % | mslp:2020:principal_outstanding |
| `publisher` | 100 % | fed |
| `edition` | 100 % | MS Facilities 2020 LLC audited financial statements FY2020 |
| `table_kind` | 100 % | stress_anchor |
| `universe` | 100 % | mslp_2020_cohort |
| `period` | 100 % | 2020 |
| `from_rating` | 100 % | principal_outstanding |
| `value` | 100 % | 16510.0 |

Never filled: `to_rating`, `horizon_years`, `value_sd`, `n_obs`

`publisher`: fed (13)
`table_kind`: stress_anchor (13)

`extra` JSON keys (sample of 13):

| key | filled | example |
|---|---|---|
| `units` | 100 % | $ millions |
| `cohort` | 100 % | 1,835 loans, $16.5bn participations, originated Jul-2020 to… |
| `note` | 15 % | program closed to new loans 2021-01-08 |

| table_kind | universe | rows |
|---|---|---|
| `stress_anchor` | `mslp_2020_cohort` | 13 |

## entities

Entity master (CIK → name, SIC, state, FYE).

### entities · `edgar_sic` — 13,545 rows

*EDGAR financial statement data sets: CIK -> SIC / state / FYE for XBRL filers* · segment `reference` · grain `borrower` · cadence: quarterly · history: 2009

<details><summary>Source notes (module docstring)</summary>

```
EDGAR Financial Statement Data Sets `sub.tsv` — CIK → SIC, state, fiscal-year end for every XBRL filer (the frames API carries
no industry code). https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets : quarterly zips (~65 MB);
we take one zip every 8 quarters from 2010 plus the latest two, union the submissions and keep the latest row per CIK.
Lands in `entities` (entity_id = CIK).
```

</details>

Dates: `last_filed` 2011-01-06 → 2026-09-30

| column | filled | example |
|---|---|---|
| `entity_id` | 100 % | 914024 |
| `entity_key` | 100 % | shawgroupinc |
| `name` | 100 % | SHAW GROUP INC |
| `sic` | 98 % | 3490 |
| `sic2` | 98 % | 34 |
| `state` | 86 % | LA |
| `country` | 96 % | US |
| `fye` | 100 % | 0831 |
| `last_filed` | 100 % | 2011-01-06 00:00:00 |

Never filled: `lei`, `naics`, `extra`


## borrower_financials

Borrower × fiscal-year fundamentals and ratios.

### borrower_financials · `edgar_fundamentals` — 129,176 rows

*EDGAR XBRL frames: annual public-company fundamentals (debt, EBITDA proxy, interest, assets) 2009+* · segment `large_corporate` · grain `borrower` · cadence: annual (frames fill as 10-Ks arrive) · history: 2009

<details><summary>Source notes (module docstring)</summary>

```
EDGAR XBRL frames — annual public-company fundamentals (leverage, coverage, size) to ground default rates by financial
characteristics when joined to `edgar_events` bankruptcies.

Frames: https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{YYYY}.json (duration facts, calendar year) and CY{YYYY}Q4I
(instants). Tags: Revenues (+RevenueFromContractWithCustomerExcludingAssessedTax fallback), OperatingIncomeLoss,
DepreciationDepletionAndAmortization, InterestExpense, NetIncomeLoss; instants Assets, Liabilities, LongTermDebt(+Noncurrent),
DebtCurrent, StockholdersEquity, CashAndCashEquivalentsAtCarryingValue. ~12 requests per year, 2009+. Lands in
`borrower_financials` (cik × fiscal year). EBITDA ≈ operating income + D&A; leverage = debt / EBITDA; coverage = EBITDA / interest.
```

</details>

Dates: `period_end` 2009-12-31 → 2025-12-31

| column | filled | example |
|---|---|---|
| `borrower_id` | 100 % | 1750 |
| `borrower_key` | 100 % | aarcorp |
| `borrower_name` | 100 % | AAR CORP. |
| `fiscal_year` | 100 % | 2009.0 |
| `period_end` | 100 % | 2009-12-31 00:00:00 |
| `country` | 100 % | US |
| `revenue` | 66 % | 1352151000.0 |
| `ebitda` | 79 % | 160600000.0 |
| `operating_income` | 71 % | 6235741000.0 |
| `interest_expense` | 59 % | 26832000.0 |
| `net_income` | 86 % | 44628000.0 |
| `total_assets` | 86 % | 1557227000.0 |
| `total_liabilities` | 71 % | 5134843.0 |
| `total_debt` | 44 % | 366660000.0 |
| `equity` | 87 % | 781448000.0 |
| `cash` | 85 % | 105703000.0 |
| `leverage` | 29 % | 1.227895392278954 |
| `interest_coverage` | 49 % | 13.163934426229508 |

Never filled: `industry_code`


`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `debt_tag` | 100 % | LongTermDebt |
| `ebit_source` | 79 % | op_income |

## covenants

Financial maintenance covenants per borrower, agreement and covenant.

### covenants · `edgar_covenants` — 9,871 rows

*Credit agreement financial covenants from EDGAR EX-10 exhibits (leverage / coverage levels, step-downs, springing, cov-lite)* · segment `large_corporate` · grain `borrower` · cadence: as filed; search refreshed monthly · history: 2015

<details><summary>Source notes (module docstring)</summary>

```
Financial maintenance covenants from credit agreements filed on EDGAR (EX-10 exhibits): type, max / min, level, step-downs, springing.

Why: the engine's cov-lite LGD add-on and any covenant-headroom view need covenant terms; FS&Notes text blocks are truncated, but filers
attach full credit agreements and amendments as EX-10 exhibits to 8-Ks / 10-Qs / 10-Ks.

fetch:
  1. EDGAR full-text search, monthly windows since 2015, one query per (phrase, form): '"credit agreement" "shall not permit" "leverage
     ratio"', '... "coverage ratio"', '"credit agreement" "springing" "leverage ratio"' over 8-K, 10-Q, 10-K; EX-10* exhibits only.
     Hits (CIK, name, adsh, file, file date) accumulate in raw/edgar_covenants/hits.json; later runs search from the newest hit − 45 days.
  2. Per company and calendar year the latest exhibit is downloaded; the cleaned text is kept gzipped in raw/edgar_covenants/text/
     (re-parsable offline; ~15 % of the HTML size), parsed (`extract_covenants`) to raw/edgar_covenants/parsed/<doc>.json, and the HTML
     deleted (CORPCREDIT_KEEP_DOCS=1 keeps it). A doc counts as done once its text is stored; transform re-parses every doc whose parse is
     older than this module, so extractor fixes apply without new downloads.

extract_covenants: every 'shall not permit' / 'will not permit' / 'shall maintain' clause, every capitalised 'Permit the … Ratio' item
under a negative-covenant lead-in, and every '… Leverage / Coverage Ratio … shall not exceed / be less than' sentence (pricing grids carry
no covenant verb, so they are not matched); the covenant metric is the first named within
250 characters (first-lien / senior secured / secured / net / total leverage, interest coverage, fixed charge coverage, minimum liquidity,
minimum EBITDA); comparator from 'greater than / exceed' (max) or 'less than' / 'at least' (min); thresholds are 'x.xx to 1.00' ratios
(0.5–15), percentages (REIT-style leverage) or dollar amounts (liquidity / EBITDA), all in order as `schedule`, the first as `threshold`.
Springing when the clause or the 350 characters before it make the test conditional ('so long as any Revolving Credit Commitment',
'Testing Condition', 'Covenant Trigger Event', 'except during a Suspension Period', a revolver-usage percentage); `applies_to` = revolver
when the condition names the revolving facility or only the Required Revolving Lenders can waive it (revolver-only covenant).
`agreement_cov_lite` = True when every covenant found is springing or revolver-only (nothing protects the term loans).

Limits: amendments often restate only the changed covenant; definitions (EBITDA add-backs) are not parsed; word-form levels ('four and
one-half to one') are missed; pricing grids are not extracted yet.
```

</details>

Dates: `doc_date` 2015-01-06 → 2026-12-18

| column | filled | example |
|---|---|---|
| `covenant_id` | 100 % | 0001193125-17-128090:d347624dex101.htm:0 |
| `borrower_id` | 100 % | 1000228 |
| `borrower_key` | 100 % | henryscheininc |
| `borrower_name` | 100 % | HENRY SCHEIN INC |
| `doc_date` | 100 % | 2017-04-19 00:00:00 |
| `doc_type` | 100 % | credit_agreement |
| `covenant_type` | 100 % | total_leverage |
| `comparator` | 100 % | max |
| `threshold` | 100 % | 3.25 |
| `units` | 100 % | x |
| `schedule` | 100 % | [3.25, 3.75] |
| `springing` | 100 % | False |
| `trigger` | 5 % | Test Condition |
| `applies_to` | 100 % | all |
| `agreement_cov_lite` | 100 % | False |
| `doc_url` | 100 % | https://www.sec.gov/Archives/edgar/data/1000228/00011931251… |

`doc_type`: credit_agreement (9,479), amendment (392)
`covenant_type`: total_leverage (2,763), interest_coverage (1,603), fixed_charge_coverage (1,367), net_leverage (1,298), other_ratio (467), first_lien_leverage (457), secured_leverage (401), min_liquidity (348), senior_secured_leverage (333), min_tangible_net_worth (292), debt_service_coverage (148), current_ratio (142), min_ebitda (130), asset_coverage (122)
`comparator`: max (5,569), min (4,302)
`units`: x (8,819), usd (770), percent (282)
`applies_to`: all (9,379), revolver (255), unknown (237)

`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `clause` | 100 % | Permit the Secured Leverage Ratio, as of the last day of an… |
| `file_type` | 100 % | EX-10.1 |
| `chars` | 100 % | 525220 |

## macro_series

Long-format time series (series_id, period, value). Series ids are '<source prefix>:<name>[:<qualifier>]'.

### macro_series · `fred` — 120,512 rows

*FRED: bank C&I charge-offs/delinquency, SLOOS, spreads, rates, cycle drivers* · segment `bank_ci` · grain `series` · cadence: daily (quarterly series ~45d after quarter end) · history: 1985 (C&I charge-offs), 1990 (SLOOS) · needs `FRED_API_KEY`

<details><summary>Source notes (module docstring)</summary>

```
FRED (St. Louis Fed) — bank C&I loan performance, SLOOS, credit spreads, rates, cycle drivers.

All series land in macro_series as 'fred:<ID>'. The CSV endpoint is bot-blocked from many hosts;
the JSON API (free key) is used when FRED_API_KEY is set. ICE BofA OAS series only carry ~3 years
of history on FRED since the licence change — use BAA10Y / AAA10Y for long-history spread work.
```

</details>

Dates: `period` 1919-01-01 → 2026-12-18

| column | filled | example |
|---|---|---|
| `series_id` | 100 % | fred:CORBLACBS |
| `name` | 100 % | Charge-off rate on C&I loans, all commercial banks (annuali… |
| `units` | 100 % | % |
| `frequency` | 100 % | Q |
| `region` | 100 % | US |
| `period` | 100 % | 1985-01-01 00:00:00 |
| `value` | 100 % | 1.28 |

Never filled: `extra`

`units`: % (86,679), index (14,938), $/bbl (9,566), $bn (4,397), USD mn (1,836), index 2017=100 (1,295), net % (870), $bn SAAR (319), USD bn (306), $mn (306)
`frequency`: D (103,169), W (8,077), Q (5,108), M (4,158)

| series family | series | from | to | example id | units |
|---|---|---|---|---|---|
| `fred` | 45 | 1919-01-01 | 2026-12-18 | `fred:CORBLACBS` | % |

### macro_series · `census_bds` — 15,940 rows

*Census Business Dynamics Statistics: employer-firm death rates by sector × size and sector × age, 1978+ (private-firm default proxy)* · segment `small_business` · grain `series` · cadence: annual (new vintage each autumn) · history: 1978

<details><summary>Source notes (module docstring)</summary>

```
Census Business Dynamics Statistics (BDS): employer-firm death rates by sector × firm size and sector × firm age, 1978+.

https://www.census.gov/data/datasets/time-series/econ/bds/bds-datasets.html lists bulk CSVs
`https://www2.census.gov/programs-surveys/bds/tables/time-series/<vintage>/bds<vintage>_sec_fz.csv` (2-digit NAICS sector × firm size)
and `..._sec_fa.csv` (sector × firm age). The Census API (api.census.gov/data/timeseries/bds) now requires a key, the CSVs do not.
Columns used: year, sector, fsize / fage, firms, firmdeath_firms (firms that exited in the 12 months to March of `year`).

death rate = firmdeath_firms(t) / firms(t−1) — the stock of firms at risk at the start of the window (first year: / (firms + deaths)).
A firm death is the exit of every establishment of the firm: voluntary closures and sales as well as failures, so this is an upper-bound
proxy for private-firm default, most informative for small firms (sizes a–d) and young firms where SBA-style lending sits.

Output: macro_series `bds:death_rate:sector=<s>:fsize=<code>` and `...:fage=<code>` (annual, percent); reference_tables
table_kind `firm_exit_rate`, universe `us_employer_firms`, from_rating '<sector>|<fsize>' with value = 1979–latest mean, extra = latest,
2009 and 2020 values, so the engine's small-business segment can use a sector × size PD prior.
```

</details>

Dates: `period` 1978-03-31 → 2023-03-31

| column | filled | example |
|---|---|---|
| `series_id` | 100 % | bds:death_rate:sector=11:fsize=a |
| `name` | 100 % | Firm death rate, NAICS 11, fsize a) 1 to 4 |
| `units` | 100 % | percent |
| `frequency` | 100 % | A |
| `region` | 100 % | US |
| `period` | 100 % | 1978-03-31 00:00:00 |
| `value` | 100 % | 16.16023893000909 |


`extra` JSON keys (sample of 5,000):

| key | filled | example |
|---|---|---|
| `firms` | 100 % | 343 |
| `deaths` | 100 % | 0.0 |
| `vintage` | 100 % | 2023 |

| series family | series | from | to | example id | units |
|---|---|---|---|---|---|
| `bds:death_rate:sector=31-33` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=31-33:fsize=a` | percent |
| `bds:death_rate:sector=55` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=55:fsize=c` | percent |
| `bds:death_rate:sector=11` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=11:fsize=a` | percent |
| `bds:death_rate:sector=51` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=51:fsize=b` | percent |
| `bds:death_rate:sector=54` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=54:fsize=h` | percent |
| `bds:death_rate:sector=72` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=72:fsize=d` | percent |
| `bds:death_rate:sector=23` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=23:fsize=a` | percent |
| `bds:death_rate:sector=52` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=52:fsize=i` | percent |
| `bds:death_rate:sector=62` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=62:fsize=a` | percent |
| `bds:death_rate:sector=56` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=56:fsize=a` | percent |
| `bds:death_rate:sector=44-45` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=44-45:fsize=j` | percent |
| `bds:death_rate:sector=61` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=61:fsize=a` | percent |
| `bds:death_rate:sector=48-49` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=48-49:fsize=d` | percent |
| `bds:death_rate:sector=53` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=53:fsize=a` | percent |
| `bds:death_rate:sector=22` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=22:fsize=f` | percent |
| `bds:death_rate:sector=81` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=81:fsize=a` | percent |
| `bds:death_rate:sector=71` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=71:fsize=j` | percent |
| `bds:death_rate:sector=21` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=21:fsize=j` | percent |
| `bds:death_rate:sector=42` | 21 | 1978-03-31 | 2023-03-31 | `bds:death_rate:sector=42:fsize=a` | percent |

### macro_series · `bdc` — 2,250 rows

*SEC BDC data sets: schedules of investments for ~130 BDCs (loan-level marks, PIK, rates)* · segment `middle_market` · grain `fund_holding` · cadence: monthly (SEC refresh); filings quarterly · history: 2022-08 reporting periods (10-K comparatives reach back one year)

<details><summary>Source notes (module docstring)</summary>

```
SEC BDC data sets — schedules of investments (XBRL soi.tsv) for every business development company.

https://www.sec.gov/data-research/sec-markets-data/bdc-data-sets : quarterly zips 2022q4-2025q4 then monthly
YYYY_MM_bdc.zip, each holding soi.tsv (one row per XBRL fact context: BDC × observation date × axis member).
Rows on the "Investment, Identifier Axis" are individual holdings: free text like
"Borrower, LLC | First lien senior secured revolving loan", with principal, cost, fair value, all-in rate,
PIK rate, floor, basis spread, maturity and acquisition date when the filer tags them.

We emit one `loans` row per (BDC, identifier) and one `loan_observations` row per (BDC, identifier, ddate),
deduplicated across filings by latest `filed`. Identifier text is parsed heuristically into borrower,
facility type, lien and spread; the raw text is kept in `extra`. Non-accrual is not a typed fact; it is
flagged from the identifier text or from the XBRL footnotes attached to the holding's facts
(datasets/num.tsv, `footnote_nonaccrual`), and filers' company-level non-accrual tags become per-BDC and
all-BDC series in `macro_series` (`bdc_nonaccrual:*`). Fair value / cost carry two labels across files
('Initial fair value of Investment' / 'Adjusted cost basis' vs 'Investment Owned, Fair Value' / '..., Cost');
prices are suppressed for undrawn commitments, par not in cost units and filing-wide scale errors.
The whole history is rebuilt on every run (fast: the files are small) so comparatives restated in later
filings win. See docs/sources.md for counts and caveats.
```

</details>

Dates: `period` 2021-09-30 → 2026-09-30

| column | filled | example |
|---|---|---|
| `series_id` | 100 % | bdc_nonaccrual:1143513:pct_fv |
| `name` | 100 % | GLADSTONE CAPITAL CORP: non-accrual % of portfolio fair val… |
| `units` | 100 % | percent |
| `frequency` | 100 % | Q |
| `region` | 100 % | US |
| `period` | 100 % | 2022-09-30 00:00:00 |
| `value` | 100 % | 0.0 |


`extra` JSON keys (sample of 2,250):

| key | filled | example |
|---|---|---|
| `bdc` | 99 % | OAKTREE GARDENS OLP, LLC |
| `basis` | 99 % | bottom_up |
| `bottom_up_pct` | 99 % | 0.0 |
| `n_holdings_flagged` | 99 % | 0 |
| `portfolio_fv` | 99 % | 1906953000.0 |
| `n_bdcs` | 1 % | 159 |
| `median_bdc` | 1 % | 0.0 |

| series family | series | from | to | example id | units |
|---|---|---|---|---|---|
| `bdc_nonaccrual:all` | 2 | 2021-12-31 | 2026-06-30 | `bdc_nonaccrual:all:pct_fv_reported` | percent |
| `bdc_nonaccrual:1920145` | 1 | 2023-09-30 | 2026-06-30 | `bdc_nonaccrual:1920145:pct_fv` | percent |
| `bdc_nonaccrual:1603480` | 1 | 2022-12-31 | 2026-06-30 | `bdc_nonaccrual:1603480:pct_fv` | percent |
| `bdc_nonaccrual:1930679` | 1 | 2022-12-31 | 2026-06-30 | `bdc_nonaccrual:1930679:pct_fv` | percent |
| `bdc_nonaccrual:1849089` | 1 | 2022-12-31 | 2026-06-30 | `bdc_nonaccrual:1849089:pct_fv` | percent |
| `bdc_nonaccrual:1869453` | 1 | 2022-12-31 | 2026-06-30 | `bdc_nonaccrual:1869453:pct_fv` | percent |
| `bdc_nonaccrual:1925531` | 1 | 2022-12-31 | 2026-06-30 | `bdc_nonaccrual:1925531:pct_fv` | percent |
| `bdc_nonaccrual:1843162` | 1 | 2022-12-31 | 2026-06-30 | `bdc_nonaccrual:1843162:pct_fv` | percent |
| `bdc_nonaccrual:1987731` | 1 | 2024-06-30 | 2026-06-30 | `bdc_nonaccrual:1987731:pct_fv` | percent |
| `bdc_nonaccrual:1278752` | 1 | 2022-03-31 | 2026-06-30 | `bdc_nonaccrual:1278752:pct_fv` | percent |
| `bdc_nonaccrual:1396440` | 1 | 2021-12-31 | 2026-06-30 | `bdc_nonaccrual:1396440:pct_fv` | percent |
| `bdc_nonaccrual:1414932` | 1 | 2022-06-30 | 2026-06-30 | `bdc_nonaccrual:1414932:pct_fv` | percent |
| `bdc_nonaccrual:1521945` | 1 | 2022-06-30 | 2026-06-30 | `bdc_nonaccrual:1521945:pct_fv` | percent |
| `bdc_nonaccrual:1653384` | 1 | 2022-12-31 | 2026-06-30 | `bdc_nonaccrual:1653384:pct_fv` | percent |
| `bdc_nonaccrual:1661306` | 1 | 2022-12-31 | 2026-06-30 | `bdc_nonaccrual:1661306:pct_fv` | percent |
| `bdc_nonaccrual:1742313` | 1 | 2022-03-31 | 2026-06-30 | `bdc_nonaccrual:1742313:pct_fv` | percent |
| `bdc_nonaccrual:1859919` | 1 | 2022-07-31 | 2026-06-30 | `bdc_nonaccrual:1859919:pct_fv` | percent |
| `bdc_nonaccrual:1885968` | 1 | 2022-12-31 | 2026-06-30 | `bdc_nonaccrual:1885968:pct_fv` | percent |
| `bdc_nonaccrual:1899996` | 1 | 2022-12-31 | 2026-03-31 | `bdc_nonaccrual:1899996:pct_fv` | percent |
| `bdc_nonaccrual:1919369` | 1 | 2023-12-31 | 2026-06-30 | `bdc_nonaccrual:1919369:pct_fv` | percent |
| `bdc_nonaccrual:1782524` | 1 | 2022-12-31 | 2026-06-30 | `bdc_nonaccrual:1782524:pct_fv` | percent |
| `bdc_nonaccrual:2012139` | 1 | 2025-06-30 | 2026-06-30 | `bdc_nonaccrual:2012139:pct_fv` | percent |
| `bdc_nonaccrual:2056516` | 1 | 2025-12-31 | 2026-06-30 | `bdc_nonaccrual:2056516:pct_fv` | percent |
| `bdc_nonaccrual:2065397` | 1 | 2025-09-30 | 2026-06-30 | `bdc_nonaccrual:2065397:pct_fv` | percent |
| `bdc_nonaccrual:2082557` | 1 | 2025-12-31 | 2026-06-30 | `bdc_nonaccrual:2082557:pct_fv` | percent |
| `bdc_nonaccrual:2082559` | 1 | 2025-12-31 | 2026-06-30 | `bdc_nonaccrual:2082559:pct_fv` | percent |
| `bdc_nonaccrual:2131040` | 1 | 2026-03-31 | 2026-06-30 | `bdc_nonaccrual:2131040:pct_fv` | percent |
| `bdc_nonaccrual:1588272` | 1 | 2022-12-31 | 2026-06-30 | `bdc_nonaccrual:1588272:pct_fv` | percent |
| `bdc_nonaccrual:1655887` | 1 | 2022-12-31 | 2026-06-30 | `bdc_nonaccrual:1655887:pct_fv` | percent |
| `bdc_nonaccrual:1666384` | 1 | 2022-12-31 | 2023-03-31 | `bdc_nonaccrual:1666384:pct_fv` | percent |
| `bdc_nonaccrual:1726548` | 1 | 2022-12-31 | 2026-06-30 | `bdc_nonaccrual:1726548:pct_fv` | percent |
| `bdc_nonaccrual:1792509` | 1 | 2022-12-31 | 2026-06-30 | `bdc_nonaccrual:1792509:pct_fv` | percent |
| `bdc_nonaccrual:1747777` | 1 | 2022-12-31 | 2026-06-30 | `bdc_nonaccrual:1747777:pct_fv` | percent |
| `bdc_nonaccrual:1834543` | 1 | 2022-12-31 | 2026-06-30 | `bdc_nonaccrual:1834543:pct_fv` | percent |
| `bdc_nonaccrual:1851277` | 1 | 2022-12-31 | 2024-09-30 | `bdc_nonaccrual:1851277:pct_fv` | percent |
| `bdc_nonaccrual:1916608` | 1 | 2022-12-31 | 2026-06-30 | `bdc_nonaccrual:1916608:pct_fv` | percent |
| `bdc_nonaccrual:1383414` | 1 | 2022-09-30 | 2026-06-30 | `bdc_nonaccrual:1383414:pct_fv` | percent |
| `bdc_nonaccrual:1418076` | 1 | 2022-11-30 | 2026-06-30 | `bdc_nonaccrual:1418076:pct_fv` | percent |
| `bdc_nonaccrual:1655888` | 1 | 2021-12-31 | 2026-06-30 | `bdc_nonaccrual:1655888:pct_fv` | percent |
| `bdc_nonaccrual:1634452` | 1 | 2022-12-31 | 2026-06-30 | `bdc_nonaccrual:1634452:pct_fv` | percent |

### macro_series · `dfast` — 2,080 rows

*Fed supervisory stress tests: bank loss rates by portfolio (2013+), scenario paths, corporate modeled loss rates, hypothetical portfolios* · segment `bank_ci` · grain `reference_table` · cadence: annual (scenarios Feb, results / methodology June) · history: 2013

<details><summary>Source notes (module docstring)</summary>

```
Federal Reserve supervisory stress tests (DFAST): bank loss rates, scenario paths, modeled loss rates, hypothetical corporate portfolios.

Replaces the hand-keyed DFAST rows in reference/parameters.json.
  results    https://www.federalreserve.gov/supervisionreg/files/public_results_DFAST_<Y>.csv — the latest file carries every exercise
             since DFAST 2013: bank × exercise × scenario projected 9-quarter loan loss rates by portfolio (C&I, CRE, first mortgage,
             card, other consumer, other, total) plus capital ratios.
  scenarios  linked from https://www.federalreserve.gov/supervisionreg/dfa-stress-tests-<Y>.htm : `<Y>_Final_Supervisory_{Baseline,
             Adverse,Severely_Adverse}_Domestic.csv` (quarterly macro paths: GDP, unemployment, BBB yield, VIX, CRE / house prices …).
  modeled loss rates
             https://www.federalreserve.gov/publications/<Y>-june-supervisory-stress-test-methodology-modeled-loss-rates.htm : loan-level
             loss-rate distribution (25th / median / 75th, portfolio average) for corporate segments sector × secured × IG/NIG, and the
             loss rates of three hypothetical corporate portfolios published as loan-level CSVs (`corporate-{low,typical,high}-risk-<Y>.csv`,
             200 loans each: rating, facility type, lien, NAICS-2, committed / utilised exposure, rate, term). The portfolios let the
             engine be run on the Fed's own book and compared with the Fed's number (`corpcredit calibrate`).

Output (all `reference_tables` unless noted):
  stress_anchor        universe `dfast_bank_<portfolio>`, from_rating = scenario: aggregate loss rate (value), cross-bank p10 / median /
                       p90 / min / max and n banks in extra; period = exercise ("DFAST 2026"). Per-bank rows under universe `dfast_bank:<rssd>`.
  modeled_loss_rate    universe `y14_corporate`, from_rating = segment (e.g. nonfinancial_secured_nig): value = portfolio-level average,
                       p25 / median / p75 in extra; from_rating `portfolio_<risk>` for the hypothetical portfolios.
  macro_series         series_id `dfast<Y>_<scenario>:<variable>`, quarterly paths.
Loss rates are 9-quarter cumulative losses as a percentage of average loan balances (results) or of initial utilised exposure (modeled).
```

</details>

Dates: `period` 2022-03-31 → 2029-03-31

| column | filled | example |
|---|---|---|
| `series_id` | 100 % | dfast2022_supervisory_baseline:real_gdp_growth |
| `name` | 100 % | DFAST 2022 Supervisory Baseline: Real GDP growth |
| `units` | 100 % | percent |
| `frequency` | 100 % | Q |
| `region` | 100 % | US |
| `period` | 100 % | 2022-03-31 00:00:00 |
| `value` | 100 % | 3.3 |

`units`: percent (1,560), level (520)

`extra` JSON keys (sample of 2,080):

| key | filled | example |
|---|---|---|
| `exercise` | 100 % | 2022 |
| `scenario` | 100 % | supervisory_severely_adverse |
| `variable` | 100 % | 5-year Treasury yield |

| series family | series | from | to | example id | units |
|---|---|---|---|---|---|
| `dfast2023_supervisory_baseline` | 16 | 2023-03-31 | 2026-03-31 | `dfast2023_supervisory_baseline:real_gdp_growth` | percent |
| `dfast2022_supervisory_severely_adverse` | 16 | 2022-03-31 | 2025-03-31 | `dfast2022_supervisory_severely_adverse:real_gdp_growth` | percent |
| `dfast2026_supervisory_severely_adverse` | 16 | 2026-03-31 | 2029-03-31 | `dfast2026_supervisory_severely_adverse:real_gdp_growth` | percent |
| `dfast2024_supervisory_baseline` | 16 | 2024-03-31 | 2027-03-31 | `dfast2024_supervisory_baseline:real_gdp_growth` | percent |
| `dfast2025_supervisory_severely_adverse` | 16 | 2025-03-31 | 2028-03-31 | `dfast2025_supervisory_severely_adverse:real_gdp_growth` | percent |
| `dfast2024_supervisory_severely_adverse` | 16 | 2024-03-31 | 2027-03-31 | `dfast2024_supervisory_severely_adverse:real_gdp_growth` | percent |
| `dfast2023_supervisory_severely_adverse` | 16 | 2023-03-31 | 2026-03-31 | `dfast2023_supervisory_severely_adverse:real_gdp_growth` | percent |
| `dfast2026_supervisory_baseline` | 16 | 2026-03-31 | 2029-03-31 | `dfast2026_supervisory_baseline:real_gdp_growth` | percent |
| `dfast2022_supervisory_baseline` | 16 | 2022-03-31 | 2025-03-31 | `dfast2022_supervisory_baseline:real_gdp_growth` | percent |
| `dfast2025_supervisory_baseline` | 16 | 2025-03-31 | 2028-03-31 | `dfast2025_supervisory_baseline:real_gdp_growth` | percent |

### macro_series · `fjc_bankruptcy` — 1,125 rows

*FJC Integrated Database: business bankruptcy cases FY2008+ (chapter, size bands, small business, prepack, disposition)* · segment `middle_market` · grain `borrower` · cadence: quarterly (cpbank18on); cpbank08to17 static · history: 2008

<details><summary>Source notes (module docstring)</summary>

```
FJC Integrated Database — bankruptcy cases filed, terminated and pending, FY2008 to present (case level, no debtor names).

https://www.fjc.gov/research/idb/bankruptcy-cases-filed-terminated-and-pending-fy-2008-present : tab-delimited text in two zips,
`textfiles/cpbank08to17.zip` (1.5 GB, static) and `textfiles/cpbank18on_0.zip` (0.9 GB, refreshed quarterly). Codebook:
`codebooks/Bankruptcy IDB Online Codebook rev 02282023.pdf`. The zips use Deflate64 ("enhanced-64k"), which Python's zipfile cannot read:
they are streamed through `unzip -p`. One row per case per snapshot (SNAPSHOT); the latest snapshot per CASEKEY is kept.

Kept: business debtors only — DBTRTYP u (corporation / LLC / LLP) or p (partnership), or NTRDBT b (business debts) when the debtor is not
an individual — filed since 2008. Fields: chapter at filing and now (ORGFLCHP / CRNTCHP, subchapter V in *SUBCHP), small-business and
prepackaged flags, estimated liabilities / assets bands (letters A–M for cases filed since 2007-12: E $1–10m, F $10–50m, G $50–100m,
H $100–500m, I $500m–1bn, J/K > $1bn), scheduled total assets / liabilities when filed, nature of business, debtor county, final
disposition (D1FDSP: A discharge … K dismissed …) and closing date.

Join to CourtListener (`courtlistener_bk`): `extra.join_key` = '<FJC district code>:<DOCKET>' where DOCKET = 2-digit year + 5-digit
sequence ('1:23-bk-10123' in district 3E -> '3E:2310123'); `courtlistener_bk` writes the same key from its courts file's `fjc_court_id`.

Output: credit_events (event_type `bankruptcy_case`, no names) and macro_series monthly counts (`fjc_bk:*`): business chapter 7,
chapter 11, subchapter V, chapter 11 with estimated liabilities ≥ $10m and ≥ $100m.
```

</details>

Dates: `period` 2008-01-01 → 2026-09-01

| column | filled | example |
|---|---|---|
| `series_id` | 100 % | fjc_bk:business_ch7 |
| `name` | 100 % | Business bankruptcy filings: ch7 (FJC IDB) |
| `units` | 100 % | count |
| `frequency` | 100 % | M |
| `region` | 100 % | US |
| `period` | 100 % | 2008-01-01 00:00:00 |
| `value` | 100 % | 568.0 |


`extra` JSON keys (sample of 1,125):

| key | filled | example |
|---|---|---|
| `note` | 100 % | latest 1-2 months incomplete (snapshot lag) |

| series family | series | from | to | example id | units |
|---|---|---|---|---|---|
| `fjc_bk` | 5 | 2008-01-01 | 2026-09-01 | `fjc_bk:business_ch7` | count |

### macro_series · `warn` — 926 rows

*WARN Act layoff / closure notices, ~40 states (Big Local News consolidated file)* · segment `middle_market` · grain `borrower` · cadence: every few hours (upstream); daily here · history: varies by state (most 2016+)

<details><summary>Source notes (module docstring)</summary>

```
WARN Act notices (plant closings / mass layoffs, 60-day advance notice) — consolidated across ~40 states by Big Local News (Stanford).

Big Local News' open pipeline (github.com/biglocalnews/warn-scraper → warn-transformer → warn-github-flow) scrapes state WARN pages every
few hours and commits a standardised file to the `transformer` branch:
https://raw.githubusercontent.com/biglocalnews/warn-github-flow/transformer/data/warn-transformer/processed/consolidated.csv (~8 MB,
~60k notices; columns hash_id, postal_code, company, location, notice_date, effective_date, jobs, is_temporary, is_closure, is_amendment).
State coverage starts at different dates (CA, TX, IL, GA largest), so national counts mix coverage changes with layoffs.

Output: credit_events event_type `warn_notice` (amount = jobs, detail = closure / layoff, borrower_key = norm_name without spaces — joins
to CourtListener / MSLP / CT UCC names), and macro_series `warn:notices` / `warn:jobs` monthly (all states in the file).
```

</details>

Dates: `period` 1987-09-01 → 2027-07-01

| column | filled | example |
|---|---|---|
| `series_id` | 100 % | warn:notices |
| `name` | 100 % | WARN notices (count), states in the Big Local News file |
| `units` | 100 % | count |
| `frequency` | 100 % | M |
| `region` | 100 % | US |
| `period` | 100 % | 1987-09-01 00:00:00 |
| `value` | 100 % | 1.0 |


`extra` JSON keys (sample of 926):

| key | filled | example |
|---|---|---|
| `note` | 100 % | state coverage changes over time |

| series family | series | from | to | example id | units |
|---|---|---|---|---|---|
| `warn` | 2 | 1987-09-01 | 2027-07-01 | `warn:notices` | count |

### macro_series · `snc` — 370 rows

*Shared National Credit report: criticized and classified syndicated commitments 1989+ (Appendix B)* · segment `bank_ci` · grain `series` · cadence: annual (report each winter / spring) · history: 1989

<details><summary>Source notes (module docstring)</summary>

```
Shared National Credit program report (OCC / Fed / FDIC): classified and criticized syndicated commitments since 1989.

https://www.occ.gov/publications-and-resources/publications/shared-national-credit-report/index-shared-national-credit-report.html lists
yearly report pages (`…/files/shared-national-credit-report-<YYYY>.html`), each linking one PDF. Appendix B ("Committed and Outstanding
Balances", $ billions) holds the full history since 1989: Special Mention, Substandard, Doubtful, Loss, Total Classified, SM + Classified,
Total Committed, Total Outstanding. The latest report's Appendix B is parsed from the PDF text (pdfplumber); each row is
'<year> $a $b $c $d $e $f $g $h'. SNC = loans ≥ $100m shared by ≥ 3 supervised institutions (≥ $100m threshold since 2018; $20m before).

Output: macro_series `snc:<measure>` (annual, USD bn) and ratios `snc:classified_pct_committed`, `snc:criticized_pct_committed`
(SM + classified). Appendix C (by industry, 2021+) is not parsed yet.
```

</details>

Dates: `period` 1989-12-31 → 2025-12-31

| column | filled | example |
|---|---|---|
| `series_id` | 100 % | snc:special_mention |
| `name` | 100 % | Shared National Credit: special mention |
| `units` | 100 % | USD bn |
| `frequency` | 100 % | A |
| `region` | 100 % | US |
| `period` | 100 % | 1989-12-31 00:00:00 |
| `value` | 100 % | 24.0 |

`units`: USD bn (296), percent (74)

`extra` JSON keys (sample of 370):

| key | filled | example |
|---|---|---|
| `report` | 100 % | snc-2025 |
| `table` | 100 % | Appendix B |

| series family | series | from | to | example id | units |
|---|---|---|---|---|---|
| `snc` | 10 | 1989-12-31 | 2025-12-31 | `snc:special_mention` | USD bn |

