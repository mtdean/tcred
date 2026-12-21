import json
import time

import pytest

from corpcredit.courtlistener import BudgetExhausted, RequestBudget


def test_budget_enforces_day_and_minute(tmp_path, monkeypatch):
    monkeypatch.setenv("COURTLISTENER_LIMITS", "2,10,3")
    b = RequestBudget(tmp_path / "budget.json")
    b.acquire(); b.acquire()
    with pytest.raises(BudgetExhausted):          # minute window full and not allowed to wait
        b.acquire(max_wait=0)
    # age the log past a minute: the third request fits, the fourth hits the daily cap
    log = json.loads((tmp_path / "budget.json").read_text())["requests"]
    (tmp_path / "budget.json").write_text(json.dumps({"requests": [t - 120 for t in log]}))
    b.acquire()
    with pytest.raises(BudgetExhausted, match="daily"):
        b.acquire(max_wait=0)
    assert b.status()["last_day"] == 3


def test_old_requests_drop_out(tmp_path, monkeypatch):
    monkeypatch.setenv("COURTLISTENER_LIMITS", "5,45,2")
    (tmp_path / "budget.json").write_text(json.dumps({"requests": [time.time() - 90000, time.time() - 90000]}))
    b = RequestBudget(tmp_path / "budget.json")
    b.acquire()
    assert b.status()["last_day"] == 1
