"""Canonical table schemas for corporate credit data.

Every source is normalised into a small set of shared tables so analysis can
span broadly syndicated loans, middle-market / private credit, bank C&I books
and small-business lending. Columns a source cannot fill are null; source-
specific extras go in the `extra` JSON column rather than widening the schema.

Grain caveat (the corporate analogue of ogdata's "well-level" warning): very
little US corporate loan performance is public at the LOAN level. The table
`loans` + `loan_observations` holds what is (fund holdings from N-PORT / BDC
schedules of investments, SBA 7(a)/504 tapes, user tapes); `bank_quarter`,
`index_series` and `reference_*` hold the aggregates everything else has to be
calibrated against. `grain` on each row says what it really is.
"""
from __future__ import annotations

import pandas as pd

TABLES: dict[str, dict[str, str]] = {
    # One row per facility (loan) per source. `loan_id` is source-native; `loan_key` is our
    # best cross-source key (LoanX / CUSIP / ISIN when present, else a hash of borrower+facility).
    "loans": {
        "loan_id": "string",
        "loan_key": "string",
        "source": "string",
        "grain": "string",              # facility | tranche | sba_loan | fund_holding
        "borrower_id": "string",        # source-native borrower id
        "borrower_key": "string",       # LEI / CIK / normalised name key
        "borrower_name": "string",
        "sponsor": "string",
        "industry_code": "string",      # NAICS where available
        "industry_scheme": "string",    # naics | moodys35 | sp_sector | gics | free_text
        "industry": "string",           # normalised sector label
        "country": "string",
        "state": "string",              # US state of borrower (SBA, BDC where disclosed)
        "facility_type": "string",      # term_loan | revolver | ddtl | second_lien | unitranche | bond | pref | equity | other
        "lien": "string",               # first | second | unsecured | subordinated
        "currency": "string",
        "original_amount": "Float64",
        "spread_bps": "Float64",        # margin over the reference rate, bps
        "reference_rate": "string",     # SOFR | LIBOR | PRIME | fixed
        "floor_bps": "Float64",
        "coupon_fixed": "Float64",      # fixed coupon % if fixed-rate
        "pik_rate": "Float64",          # contractual PIK component, %
        "origination_date": "datetime64[ns]",
        "maturity_date": "datetime64[ns]",
        "rating_orig": "string",        # issue/issuer rating at origination if known
        "covenant_lite": "boolean",
        "lender": "string",             # originating lender / BDC / fund
        "extra": "string",              # JSON
    },
    # Loan × as-of date observations: balance, mark, status. From N-PORT (monthly), BDC SOI
    # (quarterly), SBA (status at extract), user tapes (monthly).
    "loan_observations": {
        "loan_id": "string",
        "loan_key": "string",
        "source": "string",
        "holder_id": "string",          # fund / BDC CIK or series id reporting the position
        "as_of": "datetime64[ns]",
        "par": "Float64",               # principal / commitment held
        "funded": "Float64",            # funded balance (revolvers / DDTL)
        "cost": "Float64",
        "fair_value": "Float64",
        "price": "Float64",             # fair_value / par * 100 when derivable
        "coupon_pct": "Float64",        # all-in coupon as reported
        "status": "string",             # performing | non_accrual | defaulted | restructured | paid_off | charged_off
        "pik": "boolean",
        "days_past_due": "Float64",
        "rating": "string",             # internal / agency rating at as_of if reported
        "extra": "string",
    },
    # Credit events: default, bankruptcy, distressed exchange, charge-off, amendment, payoff.
    "credit_events": {
        "event_id": "string",
        "source": "string",
        "loan_id": "string",
        "borrower_key": "string",
        "borrower_name": "string",
        "event_date": "datetime64[ns]",
        "event_type": "string",         # default | bankruptcy_ch11 | bankruptcy_ch7 | distressed_exchange | charge_off | payment_default | amendment | payoff | cure
        "amount": "Float64",            # exposure at event
        "loss_amount": "Float64",       # realised loss where known (SBA charge-off)
        "recovery_rate": "Float64",     # 0-1 where known
        "resolution_date": "datetime64[ns]",
        "detail": "string",
        "extra": "string",
    },
    # Issuer / instrument rating histories (SEC Rule 17g-7 XBRL, agency press, BDC internal grades).
    "ratings": {
        "rating_id": "string",
        "source": "string",
        "agency": "string",
        "obligor_key": "string",
        "obligor_name": "string",
        "instrument_id": "string",      # CUSIP / ISIN / agency instrument id; null for issuer ratings
        "rating_type": "string",        # issuer | instrument | recovery | outlook
        "rating_date": "datetime64[ns]",
        "rating": "string",             # as published
        "rating_num": "Float64",        # 1 = AAA .. 21 = D on a common scale
        "action": "string",             # new | upgrade | downgrade | affirm | withdraw | default
        "sector": "string",
        "extra": "string",
    },
    # Bank × quarter regulatory aggregates (FDIC/FFIEC call reports, Y-9C): C&I and lease
    # balances, charge-offs, recoveries, nonaccrual, past-due, small-business loans by size.
    "bank_quarter": {
        "bank_id": "string",            # FDIC cert / RSSD
        "source": "string",
        "bank_name": "string",
        "period": "datetime64[ns]",
        "metric": "string",             # ci_loans | ci_chargeoff | ci_recovery | ci_nonaccrual | ci_pd30_89 | ci_pd90 | sb_loans_lt100k ...
        "value": "Float64",
        "units": "string",
        "extra": "string",
    },
    # Published reference tables from rating-agency studies and literature: transition matrices,
    # cumulative default curves, recovery statistics. `table_kind` says which.
    "reference_tables": {
        "ref_id": "string",
        "source": "string",
        "publisher": "string",          # moodys | sp | fitch | kbra | basel | paper:<key>
        "edition": "string",            # e.g. 2025 study, data through 2024
        "table_kind": "string",         # transition_1y | cum_default | recovery | correlation | ead_ccf
        "universe": "string",           # global_corp | us_spec_grade | lev_loans | middle_market | first_lien_tl ...
        "period": "string",             # sample window, e.g. 1983-2024
        "from_rating": "string",
        "to_rating": "string",          # for transitions; for cum_default: 'D'
        "horizon_years": "Float64",
        "value": "Float64",             # probability / recovery mean / correlation
        "value_sd": "Float64",
        "n_obs": "Float64",
        "extra": "string",
    },
    # Entity master (public filers from EDGAR; desk borrowers later): identifiers and industry codes.
    "entities": {
        "entity_id": "string",
        "source": "string",
        "entity_key": "string",
        "name": "string",
        "lei": "string",
        "sic": "string",
        "sic2": "string",
        "naics": "string",
        "state": "string",
        "country": "string",
        "fye": "string",
        "last_filed": "datetime64[ns]",
        "extra": "string",
    },
    # Borrower fundamentals by fiscal year (EDGAR XBRL frames for public companies; desk tapes for private borrowers).
    "borrower_financials": {
        "borrower_id": "string",
        "source": "string",
        "borrower_key": "string",
        "borrower_name": "string",
        "fiscal_year": "Float64",
        "period_end": "datetime64[ns]",
        "country": "string",
        "industry_code": "string",
        "revenue": "Float64",
        "ebitda": "Float64",
        "operating_income": "Float64",
        "interest_expense": "Float64",
        "net_income": "Float64",
        "total_assets": "Float64",
        "total_liabilities": "Float64",
        "total_debt": "Float64",
        "equity": "Float64",
        "cash": "Float64",
        "leverage": "Float64",
        "interest_coverage": "Float64",
        "extra": "string",
    },
    # Financial maintenance covenants from credit agreements (EDGAR EX-10 exhibits; desk credit agreements later). One row per
    # (borrower, agreement document, covenant). `threshold` is the first / current level; `schedule` holds step-downs.
    "covenants": {
        "covenant_id": "string",
        "source": "string",
        "borrower_id": "string",        # CIK for public filers
        "borrower_key": "string",
        "borrower_name": "string",
        "doc_date": "datetime64[ns]",   # filing date of the agreement / amendment
        "doc_type": "string",           # credit_agreement | amendment
        "covenant_type": "string",      # total_leverage | net_leverage | senior_secured_leverage | first_lien_leverage | secured_leverage | interest_coverage | fixed_charge_coverage | min_liquidity | min_ebitda | other
        "comparator": "string",         # max | min
        "threshold": "Float64",         # ratio (x:1) or amount / percent as stated (see `units`)
        "units": "string",              # x | percent | usd
        "schedule": "string",           # JSON list of thresholds in order of appearance (step-downs / step-ups)
        "springing": "boolean",         # tested only when a condition holds (revolver usage, suspension period ...)
        "trigger": "string",            # the springing condition as written
        "applies_to": "string",         # revolver | all | unknown
        "agreement_cov_lite": "boolean",  # no unconditional maintenance covenant found in the document
        "doc_url": "string",
        "extra": "string",
    },
    # Long-format time series: FRED charge-off / delinquency, SLOOS, index default rates,
    # distress ratios, ETF prices, bankruptcy counts, macro drivers.
    "macro_series": {
        "series_id": "string",
        "source": "string",
        "name": "string",
        "units": "string",
        "frequency": "string",
        "region": "string",
        "period": "datetime64[ns]",
        "value": "Float64",
        "extra": "string",
    },
}


def conform(df: pd.DataFrame, table: str) -> pd.DataFrame:
    """Reorder/cast a DataFrame to the canonical schema, adding missing columns as null."""
    spec = TABLES[table]
    out = pd.DataFrame(index=df.index)
    for col, dtype in spec.items():
        if col in df.columns:
            s = df[col]
            try:
                if dtype.startswith("datetime"):
                    s = pd.to_datetime(s, errors="coerce")
                    if getattr(s.dt, "tz", None) is not None:
                        s = s.dt.tz_convert(None)
                    yr = s.dt.year
                    s = s.where((yr >= 1800) & (yr <= 2200))
                    s = s.astype("datetime64[ns]")
                elif dtype == "Float64":
                    s = pd.to_numeric(s, errors="coerce").astype("Float64")
                elif dtype == "boolean":
                    s = s.astype("boolean")
                else:
                    s = s.astype("string")
            except Exception as e:  # pragma: no cover
                raise ValueError(f"{table}.{col}: cannot cast to {dtype}: {e}") from e
            out[col] = s
        else:
            out[col] = pd.Series([pd.NA] * len(df), index=df.index, dtype=dtype if dtype != "datetime64[ns]" else "datetime64[ns]")
    return out


# Common 21-notch scale used for rating_num (1 = AAA/Aaa ... 21 = D). NR/WR -> null.
RATING_SCALE: dict[str, int] = {}
for i, (sp, mdy) in enumerate([
    ("AAA", "Aaa"), ("AA+", "Aa1"), ("AA", "Aa2"), ("AA-", "Aa3"), ("A+", "A1"), ("A", "A2"), ("A-", "A3"),
    ("BBB+", "Baa1"), ("BBB", "Baa2"), ("BBB-", "Baa3"), ("BB+", "Ba1"), ("BB", "Ba2"), ("BB-", "Ba3"),
    ("B+", "B1"), ("B", "B2"), ("B-", "B3"), ("CCC+", "Caa1"), ("CCC", "Caa2"), ("CCC-", "Caa3"), ("CC", "Ca"),
    ("D", "C"),
], start=1):
    RATING_SCALE[sp] = i
    RATING_SCALE[mdy] = i
RATING_SCALE.update({"C": 20, "SD": 21, "RD": 21, "DDD": 21, "DD": 21})


def rating_to_num(s: pd.Series) -> pd.Series:
    """Map agency symbols to the common 1..21 scale (strips '(sf)', 'u', '*', outlook suffixes)."""
    clean = s.astype("string").str.replace(r"\s*\(.*\)|\*|u$|\s.*$", "", regex=True).str.strip()
    return clean.map(RATING_SCALE).astype("Float64")
