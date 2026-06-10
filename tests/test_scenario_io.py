"""YAML/dict authoring and the assumption pretty-printer for `Scenario`.

Coverage:
- dict constructor: horizon inference, NaN-padding (observables), zero-padding
  (shocks), per-model `config_overrides`, metadata pass-through.
- error paths: missing `name`, oversize lists, empty body.
- round-trip: `scenario_from_dict(scenario_to_dict(s))` reproduces the same
  observables, shocks, overrides, and key metadata.
- YAML round-trip via the library scenario (skipped if PyYAML is unavailable).
- pretty-printer: header lines, observable table renders NaN as the chosen token,
  shocks and overrides sections appear when present and not otherwise.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from macrobot.scenarios import (
    Scenario,
    ccar_severely_adverse_2026_analog,
    format_assumptions,
    scenario_from_dict,
    scenario_to_dict,
)

# ---- dict constructor ----------------------------------------------------------

def test_from_dict_infers_horizon_and_pads_observables():
    """Horizon comes from the longest list; shorter lists are NaN-padded; explicit
    `null` cells stay NaN so the back-solver leaves them unconstrained."""
    sc = scenario_from_dict({
        "name": "x",
        "observables": {
            "gdp_growth": [-1.0, -0.5, None, 0.2],   # explicit null in the middle
            "inflation":  [0.5, 0.3],                # short → tail NaN
            "bbb_spread": [3.0, 4.5, 5.0, 4.0, 3.5],  # longest → sets horizon
        },
    })
    assert sc.observables is not None
    assert sc.observables.horizon == 5
    assert sc.metadata["horizon"] == 5

    df = sc.observables.frame
    assert list(df.index) == [1, 2, 3, 4, 5]
    # gdp: explicit null + tail-pad
    gdp = df["gdp_growth"].tolist()
    assert gdp[0] == -1.0 and gdp[1] == -0.5
    assert math.isnan(gdp[2]) and gdp[3] == 0.2 and math.isnan(gdp[4])
    # inflation: pure tail pad
    inf = df["inflation"].tolist()
    assert inf[:2] == [0.5, 0.3]
    assert all(math.isnan(v) for v in inf[2:])
    # bbb: fully specified
    assert df["bbb_spread"].tolist() == [3.0, 4.5, 5.0, 4.0, 3.5]


def test_from_dict_uses_explicit_horizon_over_inferred():
    sc = scenario_from_dict({
        "name": "x",
        "horizon": 6,
        "observables": {"gdp_growth": [-1.0, -0.5]},
    })
    assert sc.observables is not None
    assert sc.observables.horizon == 6
    assert math.isnan(sc.observables.frame["gdp_growth"].iloc[-1])


def test_from_dict_shocks_zero_pad_and_overrides_pass_through():
    """Shocks have no 'unconstrained' state — short lists / nulls become zero,
    not NaN. Config overrides are stored verbatim per model."""
    sc = scenario_from_dict({
        "name": "x",
        "horizon": 4,
        "shocks": {"sw": {"em": [0.5, None], "eg": [0.1, 0.2, 0.3, 0.4]}},
        "config_overrides": {"sw": {"crpi": 2.2}},
        "metadata": {"author": "td"},
    })
    sw_shocks = sc.shocks["sw"].frame
    assert sw_shocks.shape == (4, 2)
    assert sw_shocks["em"].tolist() == [0.5, 0.0, 0.0, 0.0]
    assert sw_shocks["eg"].tolist() == [0.1, 0.2, 0.3, 0.4]
    assert sc.config_overrides == {"sw": {"crpi": 2.2}}
    assert sc.metadata["author"] == "td"


def test_from_dict_propagates_description_into_metadata():
    sc = scenario_from_dict({
        "name": "x",
        "horizon": 2,
        "observables": {"gdp_growth": [0.0, 0.0]},
        "description": "a note",
    })
    assert sc.metadata["description"] == "a note"


# ---- error paths ----------------------------------------------------------------

def test_from_dict_requires_name():
    with pytest.raises(ValueError, match="name"):
        scenario_from_dict({"observables": {"gdp_growth": [0.0]}})


def test_from_dict_rejects_oversize_list():
    """A list longer than the explicit horizon is a programmer error."""
    with pytest.raises(ValueError, match="exceeds horizon"):
        scenario_from_dict({
            "name": "x",
            "horizon": 2,
            "observables": {"gdp_growth": [0.0, 0.1, 0.2]},
        })


def test_from_dict_rejects_empty_body():
    """No observables, no shocks, no horizon — nothing to infer from."""
    with pytest.raises(ValueError, match="no observables or shocks"):
        scenario_from_dict({"name": "empty"})


# ---- round-trip (dict and YAML) -------------------------------------------------

def test_dict_round_trip_preserves_assumptions():
    """to_dict(from_dict(d)) reproduces observables, shocks, overrides, metadata."""
    src = {
        "name": "rt",
        "description": "round-trip",
        "horizon": 4,
        "observables": {
            "gdp_growth": [-1.0, -0.5, None, 0.2],
            "bbb_spread": [3.0, 4.5, 5.0, 4.0],
        },
        "shocks": {"sw": {"em": [0.5, 0.0, 0.0, 0.0]}},
        "config_overrides": {"sw": {"crpi": 2.2}},
        "metadata": {"author": "td", "tags": ["t1", "t2"]},
    }
    sc1 = scenario_from_dict(src)
    sc2 = scenario_from_dict(scenario_to_dict(sc1))

    assert sc1.name == sc2.name
    # Observables: NaN-aware equality
    pd.testing.assert_frame_equal(sc1.observables.frame, sc2.observables.frame)
    pd.testing.assert_frame_equal(sc1.shocks["sw"].frame, sc2.shocks["sw"].frame)
    assert sc1.config_overrides == sc2.config_overrides
    for k in ("description", "horizon", "author", "tags"):
        assert sc1.metadata.get(k) == sc2.metadata.get(k)


def test_yaml_round_trip_of_library_scenario():
    """Library SA-2026 analog → YAML → back: same observables and same name."""
    yaml = pytest.importorskip("yaml")
    from macrobot.scenarios import scenario_to_yaml

    sc = ccar_severely_adverse_2026_analog(horizon_q=6)
    text = scenario_to_yaml(sc)
    # Parses as valid YAML
    body = yaml.safe_load(text)
    assert body["name"] == sc.name
    assert body["horizon"] == 6

    # Full reconstruction equals original on the observable frame
    sc2 = scenario_from_dict(body)
    pd.testing.assert_frame_equal(sc.observables.frame, sc2.observables.frame)


def test_yaml_to_file_writes_disk(tmp_path):
    """`scenario_to_yaml(..., path=...)` writes a parseable file."""
    pytest.importorskip("yaml")
    from macrobot.scenarios import scenario_from_yaml, scenario_to_yaml

    sc = ccar_severely_adverse_2026_analog(horizon_q=4)
    path = tmp_path / "sc.yaml"
    scenario_to_yaml(sc, path=path)
    sc2 = scenario_from_yaml(path)
    assert sc2.name == sc.name
    pd.testing.assert_frame_equal(sc.observables.frame, sc2.observables.frame)


# ---- pretty-printer -------------------------------------------------------------

def test_format_assumptions_contains_header_and_table():
    sc = scenario_from_dict({
        "name": "demo",
        "description": "sample description",
        "horizon": 3,
        "observables": {"gdp_growth": [-1.0, None, 0.5]},
    })
    out = format_assumptions(sc)
    assert "Scenario: demo" in out
    assert "Horizon : 3 steps" in out
    assert "sample description" in out
    assert "Observable targets" in out
    assert "gdp_growth" in out
    # NaN cell renders with the default token
    assert "—" in out


def test_format_assumptions_custom_na_token():
    """The NaN token applies to data cells; the section header is fixed copy."""
    sc = scenario_from_dict({
        "name": "demo",
        "horizon": 2,
        "observables": {"gdp_growth": [None, 0.5]},
    })
    out = format_assumptions(sc, na_rep="N/A")
    # data cell uses the custom token
    data_lines = [ln for ln in out.splitlines() if ln.lstrip().startswith("1 ")]
    assert any("N/A" in ln for ln in data_lines), data_lines


def test_format_assumptions_renders_shocks_and_overrides():
    sc = scenario_from_dict({
        "name": "demo",
        "horizon": 2,
        "observables": {"gdp_growth": [0.0, 0.0]},
        "shocks": {"sw": {"em": [0.5, 0.0]}},
        "config_overrides": {"sw": {"crpi": 2.2}},
    })
    out = format_assumptions(sc)
    assert "Explicit shocks [sw]" in out
    assert "em" in out
    assert "Parameter overrides" in out
    assert "sw.crpi = 2.2" in out


def test_format_assumptions_omits_empty_sections():
    """A scenario with only observables should not print 'shocks' / 'overrides'."""
    sc = scenario_from_dict({
        "name": "demo",
        "horizon": 2,
        "observables": {"gdp_growth": [0.0, 0.0]},
    })
    out = format_assumptions(sc)
    assert "Explicit shocks" not in out
    assert "Parameter overrides" not in out


def test_format_assumptions_on_hand_built_scenario():
    """Pretty-print should also work on a Scenario built directly (no io helper)."""
    from macrobot.scenarios import ObservablePath

    frame = pd.DataFrame(
        {"gdp_growth": [-1.0, np.nan, 0.5]},
        index=pd.RangeIndex(1, 4, name="step"),
    )
    sc = Scenario(
        name="hand_built",
        observables=ObservablePath(frame=frame),
        metadata={"horizon": 3, "description": "from-Python"},
    )
    out = format_assumptions(sc)
    assert "hand_built" in out
    assert "from-Python" in out
