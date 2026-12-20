"""Tests for data/briefing_email.py — rendering and delivery behaviour."""

from __future__ import annotations

import json
import smtplib

import pytest

from cache import db
from data import briefing_email as be


def _briefing(bid="brf_mail1"):
    snap = {
        "kind": "desk_run", "headline": "Credit <decompressing> & funding tight",
        "regime_read": "Late-cycle re-tightening.",
        "conflicts": [{"desks": ["credit", "models"], "issue": "Models benign", "assessment": "Lagging"}],
        "desk_grades": [{"desk": "credit", "grade": "strong", "note": "n"}],
        "memos": [
            {"desk": "credit", "name": "Credit", "status": "ok", "error": None,
             "checks": {"verified": 24},
             "memo": {"headline": "B/CCC wider", "stance": "deteriorating", "conviction": "medium"}},
            {"desk": "consumer", "name": "Consumer", "status": "quiet", "memo": None,
             "checks": None, "error": None},
        ],
    }
    watch = [
        {"title": "BDC non-accruals", "severity": "warn", "why": "5% default onset", "desks": ["credit"], "status": "new"},
        {"title": "Card APR cap", "severity": "watch", "why": "policy", "desks": ["news_policy"], "status": "continuing"},
    ]
    db.insert_briefing({
        "id": bid, "period_label": "2026-W52", "generated_at": "2026-12-21T12:30:00+00:00",
        "model": "desks:claude-opus-5-5",
        "briefing_md": "First paragraph with **bold** text.\n\nSecond <para> & more.",
        "watch_items": json.dumps(watch), "snapshot_json": json.dumps(snap), "desk_run_id": "drn_x",
    })
    return bid


@pytest.fixture
def gmail(monkeypatch):
    monkeypatch.setattr(be.settings, "GMAIL_ADDRESS", "me@example.com")
    monkeypatch.setattr(be.settings, "GMAIL_APP_PASSWORD", "app-pass")
    monkeypatch.setattr(be.settings, "BRIEFING_EMAIL_TO", "")
    monkeypatch.setattr(be.settings, "DASHBOARD_URL", "https://dash.example")
    monkeypatch.setattr(be.time, "sleep", lambda s: None)
    sent = []
    monkeypatch.setattr(be, "_smtp_send", lambda msg: sent.append(msg))
    return sent


def test_render_escapes_and_includes_sections(fresh_db, gmail):
    subject, text, html_doc = be.render_briefing_email(db.get_briefing(_briefing()))
    assert subject.startswith("TCRED Weekly Briefing · Dec 21 · 1 new warning — Credit")
    assert "&lt;decompressing&gt; &amp; funding" in html_doc and "<decompressing>" not in html_doc
    assert "<strong>bold</strong>" in html_doc and "Second &lt;para&gt;" in html_doc
    for section in ("THE WEEK", "WATCH LIST", "DESK VIEWS", "WHERE THE DESKS DISAGREE", "NEW THIS WEEK"):
        assert section in html_doc
    assert "24 NUMBERS VERIFIED" in html_doc and "GRADE STRONG" in html_doc
    assert "https://dash.example/analyst" in html_doc
    assert "<script" not in html_doc and "<img" not in html_doc
    # plain-text alternative carries the same content, markdown stripped
    assert "First paragraph with bold text." in text and "- WARN [NEW]: BDC non-accruals" in text


def test_send_once_then_skip_unless_forced(fresh_db, gmail):
    bid = _briefing()
    assert be.send_briefing_email(bid) == {"sent": True, "reason": "ok"}
    msg = gmail[0]
    assert msg["To"] == "me@example.com" and msg["From"].endswith("<me@example.com>")
    assert msg.get_content_type() == "multipart/alternative"
    assert be.send_briefing_email(bid)["sent"] is False          # idempotent
    assert be.send_briefing_email(bid, force=True)["sent"] is True
    assert len(gmail) == 2


def test_recipient_override_and_missing_creds(fresh_db, gmail, monkeypatch):
    bid = _briefing()
    monkeypatch.setattr(be.settings, "BRIEFING_EMAIL_TO", "desk@example.com")
    be.send_briefing_email(bid)
    assert gmail[-1]["To"] == "desk@example.com"
    monkeypatch.setattr(be.settings, "GMAIL_APP_PASSWORD", "")
    assert be.send_briefing_email(_briefing("brf_mail2"))["sent"] is False


def test_retries_transient_then_gives_up_quietly(fresh_db, gmail, monkeypatch):
    bid = _briefing()
    calls = []

    def flaky(msg):
        calls.append(1)
        if len(calls) == 1:
            raise smtplib.SMTPServerDisconnected("blip")

    monkeypatch.setattr(be, "_smtp_send", flaky)
    assert be.send_briefing_email(bid)["sent"] is True and len(calls) == 2

    def down(msg):
        raise OSError("network down")

    monkeypatch.setattr(be, "_smtp_send", down)
    out = be.send_briefing_email(_briefing("brf_mail3"))
    assert out["sent"] is False and "twice" in out["reason"]
    assert be.email_status("brf_mail3") is None                    # not marked sent


def test_auth_failure_is_not_retried(fresh_db, gmail, monkeypatch):
    calls = []

    def bad_auth(msg):
        calls.append(1)
        raise smtplib.SMTPAuthenticationError(535, b"bad")

    monkeypatch.setattr(be, "_smtp_send", bad_auth)
    out = be.send_briefing_email(_briefing())
    assert out["sent"] is False and "authentication" in out["reason"] and len(calls) == 1
