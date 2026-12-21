"""macrobot macro-scenario import: translation to Z paths and file contract (offline)."""
from __future__ import annotations

import numpy as np
import pytest

from corpcredit.models import macro_scenarios as M
from corpcredit.models.scenarios import from_json

MAPPING = {"const": 0.4, "du4": -0.15, "spread": -0.3, "r2": 0.4, "n": 160, "sample": "x",
           "resid_sd": 0.5, "last_u": [4.0, 4.0, 4.0, 4.0], "last_u_quarters": ["a", "b", "c", "d"]}
SC = {"name": "fed_test_severely_adverse", "description": "test",
      "quarters": [f"2027-{m:02d}-30" for m in (3, 6, 9, 12)],
      "variables": {"unemployment_rate": [5.0, 7.0, 9.0, 9.0], "bbb_spread": [2.0, 4.0, 5.0, 3.0]}}


def test_translate_quarterly_then_monthly_with_mean_reversion():
    t = M.translate(SC, MAPPING, phi_q=0.8, months=24)
    q = np.array(t["quarterly_z"])
    expected = 0.4 - 0.15 * np.array([1.0, 3.0, 5.0, 5.0]) - 0.3 * np.array([2.0, 4.0, 5.0, 3.0])
    assert np.allclose(q, expected, atol=1e-3)
    z = np.array(t["z_path"])
    assert len(z) == 24 and np.allclose(z[:3], q[0], atol=1e-3)
    assert abs(z[-1]) < abs(z[11])                                 # reverts after the path
    sc = from_json(t, 24)                                          # simulate can read it
    assert sc.z_path is not None and len(sc.z_path) == 24


def test_schema_is_checked(tmp_path):
    bad = tmp_path / "x.json"
    bad.write_text('{"schema": "other/1", "scenarios": []}')
    with pytest.raises(ValueError):
        M.run(None, bad, tmp_path)


def test_full_contract_is_checked_on_read(tmp_path):
    handoffs = pytest.importorskip("handoffs")
    import json
    bad = tmp_path / "x.json"
    sc = {**SC, "variables": {**SC["variables"], "bbb_spread": [2.0, 4.0]}}   # 2 values for 4 quarters
    bad.write_text(json.dumps({"schema": M.SCHEMA, "generated": "2026-12-20", "source": "macrobot", "scenarios": [sc]}))
    with pytest.raises(handoffs.ContractError, match="values for 4 quarters"):
        M.run(None, bad, tmp_path)


def test_default_input_comes_from_handoffs(monkeypatch, tmp_path):
    handoffs = pytest.importorskip("handoffs")
    monkeypatch.setenv("MACROBOT_SCENARIOS", str(tmp_path / "s.json"))
    assert M.default_input() == handoffs.path("macro_scenarios") == tmp_path / "s.json"
