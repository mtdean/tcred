"""
Cover tcreddata/consensus.py — SPF, NY Fed Survey of Market Expectations and
the Atlanta Fed Market Probability Tracker (street-consensus series).
"""

from __future__ import annotations

import io
from datetime import datetime

import openpyxl
import pytest

from tcreddata import consensus
from tcreddata import store as db


def _xlsx(sheets: dict[str, list[list]]) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _series(series_id):
    with db.get_conn() as conn:
        return [(r["date"], r["value"]) for r in conn.execute(
            "SELECT date, value FROM metrics WHERE series_id = ? ORDER BY date", (series_id,))]


def _as_dict(points):
    return {(sid, d): v for sid, _, d, v in points}


# ── SPF ──────────────────────────────────────────────────────────────────────

def _spf_books():
    def sheet(var, rows, n=6):
        return [["YEAR", "QUARTER"] + [f"{var}{i}" for i in range(1, n + 1)]] + rows

    median = _xlsx({
        "UNEMP": sheet("UNEMP", [[2026, 3, 4.3, 4.2, 4.3, 4.3, 4.3, 4.32],
                                 [2026, 4, 4.1, 4.19, 4.2, 4.2, 4.29, 4.3]]),
        "BAABOND": sheet("BAABOND", [[2026, 4, "#N/A", 6.5, 6.53, 6.52, 6.52, 6.48]]),
        "SPR_BAA_TBOND": sheet("SPR_BAA_TBOND", [[2026, 4, "#N/A", 1.6, 1.63, 1.7, 1.75, 1.751]]),
        # level path: +1% a quarter from Q1→Q2, flat after except the last step
        "RGDP": sheet("RGDP", [[2026, 4, 100.0, 101.0, 101.0, 101.0, 101.0, 102.01]]),
    })
    prob = _xlsx({"RECESS": [["YEAR", "QUARTER"] + [f"RECESS{i}" for i in range(1, 6)],
                             [2026, 4, 11.5, 17.4, 20.9, 22.8, 21.8]]})
    return median, prob


class TestSpf:
    def test_horizons_map_to_the_right_columns(self):
        pts = _as_dict(consensus.parse_spf(*_spf_books()))
        # column 2 = survey quarter, 3 = next quarter, 6 = four quarters ahead
        assert pts[("SPF_UNEMP_Q0", "2026-11-15")] == 4.19
        assert pts[("SPF_UNEMP_Q1", "2026-11-15")] == 4.2
        assert pts[("SPF_UNEMP_Q4", "2026-11-15")] == 4.3
        assert pts[("SPF_UNEMP_Q4", "2026-08-15")] == 4.32
        assert pts[("SPF_BAA_SPREAD_Q4", "2026-11-15")] == 1.751

    def test_gdp_levels_become_annualised_growth(self):
        pts = _as_dict(consensus.parse_spf(*_spf_books()))
        assert pts[("SPF_RGDP_Q0", "2026-11-15")] == pytest.approx((1.01 ** 4 - 1) * 100)
        assert pts[("SPF_RGDP_Q1", "2026-11-15")] == pytest.approx(0.0)
        assert pts[("SPF_RGDP_Q4", "2026-11-15")] == pytest.approx((1.01 ** 4 - 1) * 100)
        assert pts[("SPF_RGDP_NEXT4Q", "2026-11-15")] == pytest.approx(1.0)

    def test_recession_columns(self):
        pts = _as_dict(consensus.parse_spf(*_spf_books()))
        assert pts[("SPF_RECESS_Q0", "2026-11-15")] == 11.5
        assert pts[("SPF_RECESS_Q1", "2026-11-15")] == 17.4   # the "anxious index"
        assert pts[("SPF_RECESS_Q4", "2026-11-15")] == 21.8

    def test_fetch_stores_and_skips_missing_values(self, fresh_db, monkeypatch):
        median, prob = _spf_books()
        monkeypatch.setattr(consensus, "_get",
                            lambda url: prob if url == consensus.SPF_PROB_URL else median)
        assert consensus.fetch_spf() > 0
        assert _series("SPF_UNEMP_Q4") == [("2026-08-15", 4.32), ("2026-11-15", 4.3)]
        assert _series("SPF_BAA_Q0") == [("2026-11-15", 6.5)]
        with db.get_conn() as conn:
            cats = {r[0] for r in conn.execute("SELECT DISTINCT category FROM metrics")}
        assert cats == {"consensus"}

    def test_fetch_raises_when_layout_is_unrecognised(self, fresh_db, monkeypatch):
        monkeypatch.setattr(consensus, "_get", lambda url: _xlsx({"OTHER": [["x"]]}))
        with pytest.raises(RuntimeError):
            consensus.fetch_spf()


# ── NY Fed Survey of Market Expectations ─────────────────────────────────────

_SME_COLS = ["survey_release_date", "survey_due_date", "panel_type", "subject", "question_type",
             "value_tag", "horizon_date", "aggregation", "aggregation_value"]


def _sme_book(due="2026-11-30", scale=1.0):
    rows = [_SME_COLS]

    def add(subject, qtype, tag, horizon, values, panel="Combined"):
        for agg, v in values.items():
            rows.append(["2026-11-24", due, panel, subject, qtype, tag, horizon, agg, v * scale])

    ffr = "fed_funds_target_range"
    add(ffr, "path_of_modes", "fftr_pathofmodes_20270127", "2027-01-27", {"pctl50": 0.0413})
    add(ffr, "path_of_modes", "fftr_pathofmodes_20270317", "2027-03-17",
        {"pctl25": 0.0413, "pctl50": 0.0438, "pctl75": 0.0438, "count": 60})
    add(ffr, "path_of_modes", "fftr_pathofmodes_2027q4", "2027-12-31", {"pctl50": 0.0463})
    add(ffr, "path_of_modes", "fftr_pathofmodes_2029", "2029-12-31", {"pctl50": 0.0363})
    add(ffr, "modal_point_estimate", "fftr_modalpe_longerrun", None, {"pctl50": 0.0338})
    add(ffr, "path_of_modes", "fftr_pathofmodes_2027q4", "2027-12-31", {"pctl50": 0.09}, panel="Dealer")
    add("unemployment_rate", "path_of_modes", "econoutlook_pathofmodes_unemploymentrate_2026",
        "2026-12-31", {"pctl50": 0.041})
    add("unemployment_rate", "path_of_modes", "econoutlook_pathofmodes_unemploymentrate_2027",
        "2027-12-31", {"pctl50": 0.042})
    add("real_gdp_growth", "modal_point_estimate", "realgdpgrowth_modalpe_2027", "2027-12-31",
        {"pctl50": 0.022})
    add("us_recession", "probability", "usrecession_prob_6months", "2027-05-30",
        {"pctl25": 0.15, "pctl50": 0.20, "pctl75": 0.21})
    return _xlsx({"Sheet1": rows})


class TestSme:
    def test_links_are_ordered_oldest_first(self):
        html = ('<a href="/medialibrary/media/markets/survey/2026/dec-2026-data.xlsx">x</a>'
                '<a href="/medialibrary/media/markets/survey/2024/apr-may-2024-data.xlsx">x</a>'
                '<a href="/medialibrary/media/markets/survey/2026/jan-2026-data.xlsx">x</a>'
                '<a href="/medialibrary/media/markets/survey/2026/jan-2026-data.xlsx">dup</a>')
        assert [u.rsplit("/", 1)[1] for u in consensus.sme_links(html)] == [
            "apr-may-2024-data.xlsx", "jan-2026-data.xlsx", "dec-2026-data.xlsx"]

    def test_parse_picks_horizons_and_converts_to_percent(self):
        pts = _as_dict(consensus.parse_sme(_sme_book()))
        d = "2026-11-30"   # dated at the response deadline
        assert pts[("SME_FFR_3M", d)] == pytest.approx(4.38)     # nearest to +91d: 17 March
        assert pts[("SME_FFR_3M_P25", d)] == pytest.approx(4.13)
        assert pts[("SME_FFR_12M", d)] == pytest.approx(4.63)    # combined panel, not dealers
        assert pts[("SME_FFR_LR", d)] == pytest.approx(3.38)
        assert pts[("SME_UNEMP_CY", d)] == pytest.approx(4.1)
        assert pts[("SME_UNEMP_NY", d)] == pytest.approx(4.2)
        assert pts[("SME_RGDP_NY", d)] == pytest.approx(2.2)     # older layout: point estimate only
        assert pts[("SME_US_RECESSION_6M_P75", d)] == pytest.approx(21.0)
        assert not any(sid.endswith("count") for sid, _ in pts)

    def test_first_run_backfills_then_only_rereads_newest(self, fresh_db, monkeypatch):
        index = ('<a href="/medialibrary/media/markets/survey/2026/oct-2026-data.xlsx"></a>'
                 '<a href="/medialibrary/media/markets/survey/2026/dec-2026-data.xlsx"></a>')
        fetched: list[str] = []

        def fake_get(url):
            fetched.append(url)
            if url == consensus.SME_INDEX_URL:
                return index.encode()
            return _sme_book(due="2026-10-19" if "oct" in url else "2026-11-30")

        monkeypatch.setattr(consensus, "_get", fake_get)
        assert consensus.fetch_sme() > 0
        assert [d for d, _ in _series("SME_FFR_12M")] == ["2026-10-19", "2026-11-30"]
        fetched.clear()
        consensus.fetch_sme()
        assert [u.rsplit("/", 1)[1] for u in fetched[1:]] == ["dec-2026-data.xlsx"]

    def test_bad_file_does_not_block_the_others(self, fresh_db, monkeypatch):
        index = ('<a href="/medialibrary/media/markets/survey/2026/oct-2026-data.xlsx"></a>'
                 '<a href="/medialibrary/media/markets/survey/2026/dec-2026-data.xlsx"></a>')

        def fake_get(url):
            if url == consensus.SME_INDEX_URL:
                return index.encode()
            return b"not a workbook" if "oct" in url else _sme_book()

        monkeypatch.setattr(consensus, "_get", fake_get)
        assert consensus.fetch_sme() > 0
        assert [d for d, _ in _series("SME_FFR_12M")] == ["2026-11-30"]


# ── Market Probability Tracker ───────────────────────────────────────────────

def _mpt_book():
    rows = [["date", "reference_start", "target_range", "field", "value"]]
    for day in ("2026-12-24", "2026-12-28"):
        for ref, mean in (("2027-03-17", " 463.5"), ("2027-12-15", " 475.0"), ("2029-12-19", " 410.0")):
            rows.append([day, datetime.fromisoformat(ref), "400bps - 425bps", "Rate: mean", mean])
            rows.append([day, datetime.fromisoformat(ref), "400bps - 425bps", "Prob: hike", " 74.39"])
            rows.append([day, datetime.fromisoformat(ref), "400bps - 425bps", "Prob: 400bps - 425bps", " 9.0"])
    return _xlsx({"LICENSE": [[None]], "DATA": rows})


class TestMpt:
    def test_parse_picks_windows_centred_on_the_horizon(self):
        pts = _as_dict(consensus.parse_mpt(_mpt_book()))
        assert pts[("MPT_SOFR_12M", "2026-12-28")] == pytest.approx(4.75)        # bp → %
        assert pts[("MPT_SOFR_12M_PROB_HIKE", "2026-12-28")] == pytest.approx(74.39)
        assert ("MPT_SOFR_12M", "2026-12-24") in pts
        # bucket probabilities are not stored
        assert {sid for sid, _ in pts} == {"MPT_SOFR_3M", "MPT_SOFR_3M_PROB_HIKE",
                                           "MPT_SOFR_12M", "MPT_SOFR_12M_PROB_HIKE"}

    def test_since_filters_old_days(self):
        pts = _as_dict(consensus.parse_mpt(_mpt_book(), since="2026-12-26"))
        assert {d for _, d in pts} == {"2026-12-28"}

    def test_fetch_stores(self, fresh_db, monkeypatch):
        monkeypatch.setattr(consensus, "_get", lambda url: _mpt_book())
        assert consensus.fetch_mpt() == 8
        assert _series("MPT_SOFR_12M") == [("2026-12-24", 4.75), ("2026-12-28", 4.75)]


class TestFedProjections:
    def test_points_are_dated_by_release_and_pick_the_right_years(self):
        by_year = {2026: 4.1, 2027: 4.6, 2028: 4.1}
        dec = {p[0]: p for p in consensus.sep_points("FFR", "2026-12-09", by_year, 3.4)}
        assert {k: v[3] for k, v in dec.items()} == {
            "SEP_FFR_CY": 4.1, "SEP_FFR_NY": 4.6, "SEP_FFR_12M": 4.6, "SEP_FFR_LR": 3.4}
        assert all(p[2] == "2026-12-09" for p in dec.values())
        # in March the nearer year-end is this year's; with no longer-run value none is stored
        mar = {p[0]: p[3] for p in consensus.sep_points("COREPCE", "2027-03-17", {2027: 2.7, 2028: 2.4}, None)}
        assert mar == {"SEP_COREPCE_CY": 2.7, "SEP_COREPCE_NY": 2.4, "SEP_COREPCE_12M": 2.7}

    def test_fetch_reads_each_release_once(self, fresh_db, monkeypatch):
        from tcreddata.config import settings
        monkeypatch.setattr(settings, "FRED_API_KEY", "k")
        calls = []

        def fake(path, api_key, **params):
            calls.append((path, params.get("series_id"), params.get("realtime_start")))
            if path == "series/vintagedates":
                return {"vintage_dates": ["2026-09-16", "2026-12-09"]}
            year = int(params["realtime_start"][:4])
            return {"observations": [{"date": f"{year}-01-01", "value": "4.1"},
                                     {"date": f"{year + 1}-01-01", "value": "."}]}

        monkeypatch.setattr(consensus, "_fred", fake)
        n = consensus.fetch_sep(sleep=lambda s: None)
        assert n == 2 * (5 + 4)   # per release: this year's value for five variables, a longer run for four
        with db.get_conn() as conn:
            rows = conn.execute("SELECT series_id, date, value FROM metrics WHERE series_id = 'SEP_UNEMP_CY' "
                                "ORDER BY date").fetchall()
        assert [(r["date"], r["value"]) for r in rows] == [("2026-09-16", 4.1), ("2026-12-09", 4.1)]
        calls.clear()
        assert consensus.fetch_sep(sleep=lambda s: None) == 0
        assert [x[0] for x in calls] == ["series/vintagedates"]

    def test_no_key_means_no_fetch(self, fresh_db, monkeypatch):
        from tcreddata.config import settings
        monkeypatch.setattr(settings, "FRED_API_KEY", "")
        assert consensus.fetch_sep() == 0


class TestEcbForecasterSurvey:
    SERIES = {
        "SPF.Q.U2.HICP.POINT.2026.Q.AVG": [("2026-07-01", 2.73), ("2026-10-01", 2.99)],
        "SPF.Q.U2.HICP.POINT.2027.Q.AVG": [("2026-10-01", 2.634), ("2027-01-01", 2.5)],
        "SPF.Q.U2.HICP.POINT.2028.Q.AVG": [("2026-10-01", 1.99)],          # two years out: not kept
        "SPF.Q.U2.UNEM.POINT.LT.Q.AVG": [("2026-10-01", 6.14), ("2027-01-01", None)],
        "SPF.Q.U2.CORE.POINT.2027.Q.AVG": [("2026-10-01", 2.2)],           # a topic we do not track
    }

    def test_targets_become_horizons_dated_by_survey_round(self):
        got = {(p[0], p[2]): p[3] for p in consensus.parse_ecb_spf(self.SERIES)}
        assert got == {
            ("ECBSPF_HICP_CY", "2026-08-01"): 2.73, ("ECBSPF_HICP_CY", "2026-11-01"): 2.99,
            ("ECBSPF_HICP_NY", "2026-11-01"): 2.634,
            ("ECBSPF_HICP_CY", "2027-02-01"): 2.5,     # the 2027 target is "this year" by the 2027 Q1 round
            ("ECBSPF_UNEMP_LR", "2026-11-01"): 6.14,
        }

    def test_fetch_stores_and_then_asks_only_for_recent_rounds(self, fresh_db, monkeypatch):
        from tcreddata import global_europe
        starts = []

        def fake(flow, key, start="1990"):
            starts.append(start)
            return self.SERIES

        monkeypatch.setattr(global_europe, "ecb_multi", fake)
        assert consensus.fetch_ecb_spf() == 5
        assert consensus.fetch_ecb_spf() == 5
        assert starts[0] == "2000" and starts[1] != "2000"


class TestBankOfEnglandSurvey:
    @staticmethod
    def _book(with_cpi=True):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Q1a"
        ws.append(["Question 1a: Bank Rate"])
        ws.append([None, "25th percentile", "50th percentile", "75th percentile", "Number of responses"])
        ws.append(["4 February 2027 MPC", 4.25, 4.25, 4.25, 80])
        ws.append(["One year ahead (November 2027 MPC)", 4, 4.25, 4.5, 80])
        ws.append(["Two years ahead (Nov 2028)", 3.25, 3.5, 3.75, 78])
        if with_cpi:
            ws2 = wb.create_sheet("Q2a")
            ws2.append([None, "25th percentile", "50th percentile", "75th percentile", "Number of responses"])
            ws2.append(["One year ahead", 2.5, 3, 3.3, 73])
            ws2.append(["Five years ahead", 2, 2, 2.4, 70])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def test_reads_the_year_ahead_quartiles(self):
        got = {p[0]: p[3] for p in consensus.parse_boe_mps(self._book(), "2026-11-01")}
        assert got == {"BOEMPS_BANKRATE_1Y": 4.25, "BOEMPS_BANKRATE_1Y_P25": 4.0, "BOEMPS_BANKRATE_1Y_P75": 4.5,
                       "BOEMPS_BANKRATE_2Y": 3.5, "BOEMPS_BANKRATE_2Y_P25": 3.25, "BOEMPS_BANKRATE_2Y_P75": 3.75,
                       "BOEMPS_CPI_1Y": 3.0, "BOEMPS_CPI_1Y_P25": 2.5, "BOEMPS_CPI_1Y_P75": 3.3}

    def test_fetch_tries_each_month_once_and_skips_missing_ones(self, fresh_db, monkeypatch):
        from datetime import date
        book = self._book()
        asked = []

        class Resp:
            def __init__(self, ok):
                self.status_code = 200 if ok else 302
                self.headers = {"content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"} if ok else {}
                self.content = book

        def fake_get(url, headers=None, timeout=None, allow_redirects=True):
            asked.append(url)
            assert allow_redirects is False
            return Resp("november-2026" in url or "february-2026" in url)

        monkeypatch.setattr(consensus.requests, "get", fake_get)
        assert consensus.fetch_boe_mps(date(2026, 12, 31), sleep=lambda s: None) == 18
        assert len(asked) == 24
        assert _series("BOEMPS_CPI_1Y") == [("2026-02-01", 3.0), ("2026-11-01", 3.0)]
        asked.clear()
        assert consensus.fetch_boe_mps(date(2026, 12, 31), sleep=lambda s: None) == 0
        assert len(asked) == 2 and all("november" not in u for u in asked)   # December and October retried
