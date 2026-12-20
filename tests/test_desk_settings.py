"""Desk settings: bad-PIK cut-off overrides and the private-credit-weight scenario."""
from __future__ import annotations

import numpy as np
import pytest

from corpcredit.models import scenarios
from corpcredit.models.params import PIK_SPLIT, ParameterSet
from corpcredit.models.tape import tape_from_dict

LOANS = [{"loan_id": "a", "borrower": "a", "segment": "middle_market", "facility_type": "term_loan",
          "lien": "first", "par": 1e6, "spread_bps": 550, "maturity": "2031-01-01"}]


def test_cutoff_overrides_reach_loan_inputs():
    ps = ParameterSet.default()
    t = tape_from_dict({"as_of": "2026-01-01", "loans": LOANS}).loans
    base = ps.loan_inputs(t, 12)
    assert base["p_hard"][0] == PIK_SPLIT[0]["p_hard_given_broad"]
    ps.p_hard_given_broad, ps.soft_severity, ps.mm_broad_scale = 0.47, 0.21, 1.2
    alt = ps.loan_inputs(t, 12)
    assert alt["p_hard"][0] == 0.47 and alt["soft_severity"][0] == 0.21
    assert np.allclose(alt["hazard"][0], np.clip(base["hazard"][0] * 1.2, 0, 0.5))


def test_private_weight_scenario_interpolates():
    try:
        z = [scenarios.named(f"current_w{w}", 6).z_path[0] for w in (0, 50, 100)]
    except ValueError:
        pytest.skip("nowcast outputs not built on this machine")
    assert np.isclose(z[1], (z[0] + z[2]) / 2)
