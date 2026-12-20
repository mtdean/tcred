"""doctor.run offline and paths.redact."""
from corpcredit import doctor
from corpcredit.paths import redact


def test_redact_hides_credentials_in_urls():
    s = redact("GET https://api.stlouisfed.org/x?series_id=A&api_" + "key=SECRETVALUE&file_type=json")
    assert "SECRETVALUE" not in s and "series_id=A" in s


def test_doctor_offline_runs():
    rows = doctor.run(network=False)
    assert {r["status"] for r in rows} <= {"PASS", "WARN", "FAIL"}
    assert any(r["check"].startswith("archive raw/etf_holdings") for r in rows)
    assert not any("SECRETVALUE" in r["detail"] for r in rows)
