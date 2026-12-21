import numpy as np
import pytest

from corpcredit.models import metrics, scenarios
from corpcredit.models.params import ParameterSet
from corpcredit.models.simulate import simulate
from corpcredit.models.tape import tape_from_dict


def _tape(n=300, rating="B", segment="bsl", **kw):
    loans = [{"loan_id": f"L{i}", "borrower": f"B{i}", "industry": f"I{i % 10}", "segment": segment, "facility_type": "term_loan", "lien": "first",
              "par": 1e6, "spread_bps": 400, "maturity": "2031-01-01", "rating": rating, "non_call_months": 120, **kw} for i in range(n)]
    return tape_from_dict({"as_of": "2026-01-01", "loans": loans})


@pytest.fixture(scope="module")
def ps():
    return ParameterSet.default()


def test_one_year_default_rate_matches_sp_cohort_mean_and_dispersion(ps):
    res = simulate(_tape(), ps, scenarios.named("base", 12), sims=2000, seed=11, horizon_months=12)
    dr = (res.default_month >= 0).mean(axis=1)
    assert abs(dr.mean() - 0.0293) < 0.006          # S&P B 1981-2024 mean 2.93 %
    assert 0.015 < dr.std() < 0.045                   # S&P stdev 3.21 % (we have 300 names so sampling noise adds a little)
    assert dr.max() > 0.10                            # tail years like 1991 / 2001 / 2009 (max 13.84 %) must be reachable


def test_ttc_pin_is_below_stochastic_mean_for_low_grades(ps):
    base = simulate(_tape(), ps, scenarios.named("base", 12), sims=1500, seed=2, horizon_months=12)
    ttc = simulate(_tape(), ps, scenarios.named("ttc", 12), sims=1500, seed=2, horizon_months=12)
    assert (ttc.default_month >= 0).mean() < (base.default_month >= 0).mean()


def test_severe_scenario_hits_target_default_rate(ps):
    # severe_agency = 11 % 1y SG default at the trough; in the first 12 months z is still falling, so expect well above TTC and below 11 %
    res = simulate(_tape(), ps, scenarios.named("severe_agency", 60), sims=800, seed=3, horizon_months=24)
    dr = (res.default_month >= 0).mean()
    assert 0.08 < dr < 0.30


def test_scenario_ladder_is_ordered():
    # adverse < severe_agency (11 % SG) < severe (Fed DFAST-calibrated) < depression, by trough depth
    trough = {n: scenarios.named(n, 24).z_path.min() for n in ("adverse", "severe_agency", "severe", "depression")}
    assert trough["adverse"] > trough["severe_agency"] > trough["severe"] > trough["depression"]
    assert abs(trough["severe"] - scenarios.SEVERE_DFAST_TROUGH_Z) < 1e-9


def test_middle_market_multiplier_and_lgd_haircut(ps):
    b = simulate(_tape(segment="bsl"), ps, scenarios.named("ttc", 12), sims=800, seed=4, horizon_months=12)
    m = simulate(_tape(segment="middle_market"), ps, scenarios.named("ttc", 12), sims=800, seed=4, horizon_months=12)
    assert (m.default_month >= 0).mean() > (b.default_month >= 0).mean() * 1.15
    lgd_b = np.nanmean(np.where(b.default_month >= 0, b.loss / np.maximum(b.ead_at_default, 1), np.nan))
    lgd_m = np.nanmean(np.where(m.default_kind == 1, m.loss / np.maximum(m.ead_at_default, 1), np.nan))   # hard defaults only
    assert lgd_m > lgd_b + 0.05
    assert (b.default_kind != 2).all()                                    # BSL: agency definition, every default hard


def test_middle_market_two_default_definitions(ps):
    from corpcredit.models.params import PIK_SPLIT
    m = simulate(_tape(n=60, segment="middle_market"), ps, scenarios.named("ttc", 24), sims=600, seed=8, horizon_months=24)
    d = m.default_kind[m.default_month >= 0]
    share_hard = (d == 1).mean()
    assert abs(share_hard - PIK_SPLIT[0]["p_hard_given_broad"]) < 0.05
    soft = np.where(m.default_kind == 2, m.loss / np.maximum(m.ead_at_default, 1), np.nan)
    hard = np.where(m.default_kind == 1, m.loss / np.maximum(m.ead_at_default, 1), np.nan)
    assert np.nanmean(soft) < 0.6 * np.nanmean(hard)
    out = metrics.summarize(m)
    assert out["defaults"]["hard"]["annualized_default_rate_pct"] < out["defaults"]["annualized_default_rate_pct"]


def test_good_pik_raises_pd(ps):
    doc = {"as_of": "2026-01-01", "loans": [
        {"loan_id": "C", "borrower": "C", "segment": "middle_market", "facility_type": "term_loan", "lien": "first", "par": 1e6, "spread_bps": 550, "maturity": "2031-01-01", "rating": "B"},
        {"loan_id": "P", "borrower": "P", "segment": "middle_market", "facility_type": "term_loan", "lien": "first", "par": 1e6, "spread_bps": 550, "pik_bps": 200, "maturity": "2031-01-01", "rating": "B"}]}
    h = ps.loan_inputs(tape_from_dict(doc).loans, 12)["hazard"]
    assert h[1].sum() > 1.8 * h[0].sum()


def test_no_default_cashflows_recover_coupon(ps):
    t = _tape(n=20, rating="AAA")
    t.loans["ov_cpr"] = 0.0
    res = simulate(t, ps, scenarios.named("ttc", 12), sims=200, seed=5, horizon_months=60)
    out = metrics.summarize(res)
    irr = out["returns"]["irr"]["p50"]
    assert abs(irr - (ps.sofr + 0.04)) < 0.006       # SOFR + 400 bps, bullet, no losses
    assert out["loss"]["expected"] < out["exposure"] * 0.002


def test_es_contributions_add_up_and_facilities_of_a_borrower_default_together(ps):
    doc = {"as_of": "2026-01-01", "loans": []}
    for i in range(50):
        doc["loans"].append({"loan_id": f"T{i}", "borrower": f"B{i}", "segment": "middle_market", "facility_type": "term_loan", "lien": "first", "par": 1e6, "spread_bps": 500, "maturity": "2030-01-01", "rating": "B-"})
        doc["loans"].append({"loan_id": f"R{i}", "borrower": f"B{i}", "segment": "middle_market", "facility_type": "revolver", "lien": "first", "par": 2e5, "funded": 5e4, "spread_bps": 500, "maturity": "2030-01-01", "rating": "B-"})
    res = simulate(tape_from_dict(doc), ps, scenarios.named("base", 48), sims=600, seed=6, horizon_months=48)
    out = metrics.summarize(res)
    contrib = sum(r["es99_contribution"] for r in out["by_loan"])
    assert abs(contrib - out["loss"]["es"]["99"]) / out["loss"]["es"]["99"] < 0.02
    tl = res.default_month[:, 0::2] >= 0; rv = res.default_month[:, 1::2] >= 0
    assert (tl == rv).mean() > 0.999                  # same borrower => same default event
    # revolver EAD at default includes CCF * undrawn on top of funded 50k
    from corpcredit.models.params import CCF_DEFAULTS
    ccf = CCF_DEFAULTS["revolver"][0]
    ead_r = res.ead_at_default[:, 1::2][rv]
    assert np.allclose(ead_r.min(), 5e4 + ccf * 1.5e5, rtol=0.02) or ead_r.min() > 5e4 + 0.5 * ccf * 1.5e5


def test_small_business_pd_uses_sba_industry_and_size(ps):
    from corpcredit.models.params import small_business_pd5y
    assert small_business_pd5y("45", 30e3) > small_business_pd5y("62", 1.5e6) * 5   # retail micro-loan vs healthcare $1.5m
    assert 0.002 <= small_business_pd5y(None, None) <= 0.6
    doc = {"as_of": "2026-01-01", "loans": [
        {"loan_id": "A", "borrower": "A", "segment": "small_business", "facility_type": "term_loan", "lien": "first", "par": 30e3, "spread_bps": 300, "maturity": "2033-01-01", "industry": "45", "origination": "2025-12-01"},
        {"loan_id": "B", "borrower": "B", "segment": "small_business", "facility_type": "term_loan", "lien": "first", "par": 1.5e6, "spread_bps": 300, "maturity": "2033-01-01", "industry": "62", "origination": "2025-12-01"}]}
    inp = ps.loan_inputs(tape_from_dict(doc).loans, 84)
    cum5 = 1 - np.prod(1 - inp["hazard"][:, :60], axis=1)
    assert cum5[0] > 3 * cum5[1]
    # seasoning: year-0 hazard well below year-3 hazard for a new small-business loan
    h = inp["hazard"][0]
    assert h[:12].mean() < 0.3 * h[36:48].mean()


def test_price_implied_pd_floor_decays(ps):
    doc = {"as_of": "2026-01-01", "loans": [
        {"loan_id": "P", "borrower": "P", "segment": "bsl", "facility_type": "term_loan", "lien": "first", "par": 1e6, "spread_bps": 400, "maturity": "2031-01-01", "rating": "B", "overrides": {"price": 75.0}},
        {"loan_id": "Q", "borrower": "Q", "segment": "bsl", "facility_type": "term_loan", "lien": "first", "par": 1e6, "spread_bps": 400, "maturity": "2031-01-01", "rating": "B"}]}
    inp = ps.loan_inputs(tape_from_dict(doc).loans, 60)
    pd1_p = 1 - np.prod(1 - inp["hazard"][0, :12]); pd1_q = 1 - np.prod(1 - inp["hazard"][1, :12])
    assert pd1_p > 0.05 and pd1_q < 0.04                     # 70-80 price bucket: ~8 % annualised vs single-B 2.9 %
    assert abs(inp["hazard"][0, 36] - inp["hazard"][1, 36]) < 1e-9   # back on the rating curve after the decay window


def test_fundamentals_pd_is_monotone_and_drives_unrated_curves(ps):
    from corpcredit.models.params import fundamentals_pd_1y
    assert fundamentals_pd_1y(2.0, 6.0) < fundamentals_pd_1y(5.0, 2.5) < fundamentals_pd_1y(9.0, 0.8)
    assert fundamentals_pd_1y(None, None) is None
    assert fundamentals_pd_1y(5.0, 2.5, private=False) < fundamentals_pd_1y(5.0, 2.5, private=True)
    assert abs(fundamentals_pd_1y(5.0, 2.0, segment="middle_market") - 0.045) < 1e-9   # level anchor for the typical MM profile
    doc = {"as_of": "2026-01-01", "loans": [
        {"loan_id": "LO", "borrower": "LO", "segment": "middle_market", "facility_type": "term_loan", "lien": "first", "par": 1e7, "spread_bps": 500, "maturity": "2031-01-01", "financials": {"leverage": 2.5, "interest_coverage": 5.0}},
        {"loan_id": "HI", "borrower": "HI", "segment": "middle_market", "facility_type": "term_loan", "lien": "first", "par": 1e7, "spread_bps": 500, "maturity": "2031-01-01", "financials": {"leverage": 8.5, "interest_coverage": 0.9}}]}
    inp = ps.loan_inputs(tape_from_dict(doc).loans, 24)
    pd1 = 1 - np.prod(1 - inp["hazard"][:, :12], axis=1)
    assert pd1[1] > 4 * pd1[0]
    assert 0.002 < pd1[0] < 0.03 and 0.05 < pd1[1] < 0.30


def test_mm_mark_table_orders_pd(ps):
    def pd1(price, pik):
        doc = {"as_of": "2026-01-01", "loans": [{"loan_id": "X", "borrower": "X", "segment": "middle_market", "facility_type": "term_loan", "lien": "first",
                                                  "par": 1e6, "spread_bps": 550, "maturity": "2031-01-01", "pik_bps": 200 if pik else 0, "overrides": {"price": price}}]}
        h = ps.loan_inputs(tape_from_dict(doc).loans, 36)["hazard"][0]
        return 1 - np.prod(1 - h[:12]), h
    par_cash, h0 = pd1(100, False)
    assert par_cash < pd1(85, False)[0] < pd1(85, True)[0] < pd1(75, True)[0]
    assert pd1(95, True)[0] > pd1(95, False)[0]
    # the mark effect fades: month 30 hazard is the unmarked segment hazard
    doc = {"as_of": "2026-01-01", "loans": [{"loan_id": "Y", "borrower": "Y", "segment": "middle_market", "facility_type": "term_loan", "lien": "first",
                                              "par": 1e6, "spread_bps": 550, "maturity": "2031-01-01"}]}
    hu = ps.loan_inputs(tape_from_dict(doc).loans, 36)["hazard"][0]
    assert abs(h0[30] - hu[30]) < 1e-9 and h0[0] < hu[0]
