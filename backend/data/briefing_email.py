"""
backend/data/briefing_email.py — email the weekly desk briefing.

Renders a briefing (narrative, watch list, desk views, disagreements) as a
multipart email — an HTML part built for mail clients (table layout, inline
styles, no external images or scripts, ~640px, readable on a phone) plus a
plain-text alternative — and sends it through Gmail SMTP with the app password
the newsletter ingest already uses. From and To are your own address, so it
lands in the inbox rather than spam.

Behaviour:
  * at most one email per briefing — a sent briefing is recorded in `meta`
    (`briefing_email_sent:<id>`), so a re-run never double-sends (force=True
    overrides for a manual resend)
  * one retry on transient SMTP/network errors; a failure is logged and
    returned, never raised into the briefing job
  * silent no-op without GMAIL_ADDRESS / GMAIL_APP_PASSWORD
Recipient: BRIEFING_EMAIL_TO, else GMAIL_ADDRESS (both in .env — repo is public).
"""

from __future__ import annotations

import html
import json
import logging
import re
import smtplib
import time
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import Optional
from zoneinfo import ZoneInfo

from cache import db
from config import settings

logger = logging.getLogger(__name__)

_ET = ZoneInfo("America/New_York")
_SMTP_HOST, _SMTP_PORT = "smtp.gmail.com", 587
_SENT_KEY = "briefing_email_sent:{id}"

# Palette: dark-native, matching the dashboard's terminal look, and declared
# dark-only (color-scheme meta + CSS). A light design that claims "light dark"
# support gets half-adapted by mail clients in dark mode (background darkened,
# text left dark → unreadable); a dark-only email is left as designed in both
# light- and dark-mode clients. Backgrounds are also set as bgcolor attributes
# because some clients strip background styles.
_C = {
    "canvas": "#0b0b0b", "card": "#151515", "ink": "#e8e8e8", "muted": "#9a9a9a",
    "rule": "#2a2a2a", "band": "#0f0f0f", "accent": "#ff9900", "callout": "#1f1a12",
    "warn": "#ff5c4d", "watch": "#5b9bdf", "info": "#9a9a9a",
    "improving": "#2fcf8a", "stable": "#9a9a9a", "deteriorating": "#ff5c4d", "mixed": "#f0a830",
}
_FONT = ("-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, "
         "sans-serif")
_MONO = "'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace"


# ── Text helpers ────────────────────────────────────────────────────────────

def _inline_md(text: str) -> str:
    """Escape, then the little markdown the evaluator uses: **bold**, *italic*."""
    out = html.escape(text)
    out = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(r"(?<![\*\w])\*(?!\s)(.+?)(?<!\s)\*(?!\*)", r"<em>\1</em>", out)
    return out


def _paragraphs(md: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", md or "") if p.strip()]


def _pill(label: str, color: str) -> str:
    return (f'<span style="display:inline-block;font-family:{_MONO};font-size:10px;'
            f'letter-spacing:0.06em;color:{color};border:1px solid {color};border-radius:3px;'
            f'padding:1px 5px;white-space:nowrap;">{html.escape(label.upper())}</span>')


def _section(title: str) -> str:
    return (f'<tr><td style="padding:22px 28px 8px 28px;font-family:{_MONO};font-size:11px;'
            f'letter-spacing:0.12em;color:{_C["accent"]};">{html.escape(title)}</td></tr>')


# ── Rendering ───────────────────────────────────────────────────────────────

def _load(briefing: dict) -> tuple[dict, list[dict], list[dict], list[dict]]:
    snap = json.loads(briefing.get("snapshot_json") or "{}")
    watch = json.loads(briefing.get("watch_items") or "[]") or []
    memos = snap.get("memos") or []
    conflicts = snap.get("conflicts") or []
    return snap, watch, memos, conflicts


def render_briefing_email(briefing: dict) -> tuple[str, str, str]:
    """→ (subject, plain_text, html) for a stored briefing row."""
    snap, watch, memos, conflicts = _load(briefing)
    generated = datetime.fromisoformat(briefing["generated_at"]).astimezone(_ET)
    date_label = generated.strftime("%a %b %-d, %Y")
    headline = snap.get("headline") or ""
    regime = snap.get("regime_read") or ""
    grades = {g["desk"]: g for g in snap.get("desk_grades") or []}
    new_warns = [w for w in watch if w.get("severity") == "warn"
                 and w.get("status") in ("new", "escalated")]

    subject = f"TCRED Weekly Briefing · {generated.strftime('%b %-d')}"
    if new_warns:
        subject += f" · {len(new_warns)} new warning{'s' if len(new_warns) > 1 else ''}"
    if headline:
        subject += f" — {headline}"
    if len(subject) > 160:
        subject = subject[:157].rstrip() + "…"

    # ── plain text ──
    blocks = [f"TCRED WEEKLY BRIEFING — {briefing['period_label']} — {date_label}"]
    if headline:
        blocks.append(headline)
    if regime:
        blocks.append(f"Regime: {regime}")
    if new_warns:
        blocks.append("NEW THIS WEEK: " + "; ".join(w["title"] for w in new_warns))
    blocks += [re.sub(r"\*{1,2}(.+?)\*{1,2}", r"\1", p) for p in _paragraphs(briefing["briefing_md"])]
    text = "\n\n".join(blocks) + "\n"
    if watch:
        text += "\nWATCH LIST\n"
        for w in watch:
            tag = f" [{w['status'].upper()}]" if w.get("status") in ("new", "escalated") else ""
            desks = f" ({', '.join(w.get('desks') or [])})" if w.get("desks") else ""
            text += f"- {w.get('severity', '').upper()}{tag}: {w.get('title')} — {w.get('why')}{desks}\n"
    if memos:
        text += "\nDESK VIEWS\n"
        for m in memos:
            memo = m.get("memo")
            if memo:
                text += f"- {m['name']} [{memo['stance']}, {memo['conviction']} conviction]: {memo['headline']}\n"
            else:
                text += f"- {m['name']}: {m['status']}\n"
    if conflicts:
        text += "\nWHERE THE DESKS DISAGREE\n"
        for c in conflicts:
            text += f"- {' x '.join(c.get('desks') or [])}: {c.get('issue')} — {c.get('assessment')}\n"
    if settings.DASHBOARD_URL:
        text += f"\nOpen in the dashboard: {settings.DASHBOARD_URL.rstrip('/')}/analyst\n"

    # ── HTML ──
    rows: list[str] = []
    rows.append(
        f'<tr><td bgcolor="{_C["band"]}" style="background:{_C["band"]};padding:18px 28px;'
        f'border-bottom:1px solid {_C["rule"]};">'
        f'<div style="font-family:{_MONO};font-size:13px;font-weight:700;color:{_C["accent"]};'
        f'letter-spacing:0.08em;">&lt;TCRED&gt; WEEKLY BRIEFING</div>'
        f'<div style="font-family:{_MONO};font-size:11px;color:#9a9a9a;margin-top:4px;">'
        f'{html.escape(briefing["period_label"])} · {html.escape(date_label)}</div></td></tr>'
    )
    if headline:
        rows.append(
            f'<tr><td style="padding:24px 28px 6px 28px;font-family:{_FONT};font-size:21px;'
            f'line-height:1.3;font-weight:700;color:{_C["ink"]};">{_inline_md(headline)}</td></tr>'
        )
    if regime:
        rows.append(
            f'<tr><td style="padding:10px 28px 4px 28px;"><div style="border-left:3px solid '
            f'{_C["accent"]};padding:8px 12px;background:{_C["callout"]};font-family:{_FONT};font-size:14px;'
            f'line-height:1.5;color:{_C["ink"]};"><span style="font-family:{_MONO};font-size:10px;'
            f'letter-spacing:0.1em;color:{_C["accent"]};">REGIME&nbsp;&nbsp;</span>'
            f'{_inline_md(regime)}</div></td></tr>'
        )
    if new_warns:
        items = "".join(
            f'<div style="margin:4px 0;">{_pill(w["status"], _C["warn"])}&nbsp; '
            f'<strong>{html.escape(w["title"])}</strong></div>' for w in new_warns)
        rows.append(
            f'<tr><td style="padding:12px 28px 0 28px;"><div style="border:1px solid {_C["warn"]};'
            f'border-radius:4px;padding:10px 12px;font-family:{_FONT};font-size:14px;color:{_C["ink"]};">'
            f'<div style="font-family:{_MONO};font-size:10px;letter-spacing:0.1em;color:{_C["warn"]};'
            f'margin-bottom:4px;">NEW THIS WEEK</div>{items}</div></td></tr>'
        )
    rows.append(_section("THE WEEK"))
    for p in _paragraphs(briefing["briefing_md"]):
        rows.append(
            f'<tr><td style="padding:0 28px 14px 28px;font-family:{_FONT};font-size:15px;'
            f'line-height:1.6;color:{_C["ink"]};">{_inline_md(p)}</td></tr>'
        )
    if watch:
        rows.append(_section("WATCH LIST"))
        items = []
        for w in watch:
            sev = w.get("severity", "info")
            status = w.get("status")
            tags = _pill(sev, _C.get(sev, _C["info"]))
            if status in ("new", "escalated"):
                tags += "&nbsp;" + _pill(status, _C["accent"] if status == "new" else _C["warn"])
            desks = (f'<div style="font-family:{_MONO};font-size:10px;color:{_C["muted"]};'
                     f'margin-top:3px;">{html.escape(", ".join(w.get("desks") or []))}</div>'
                     if w.get("desks") else "")
            items.append(
                f'<tr><td style="padding:9px 0;border-top:1px solid {_C["rule"]};font-family:{_FONT};'
                f'font-size:14px;line-height:1.5;color:{_C["ink"]};">{tags}<div style="margin-top:4px;">'
                f'<strong>{html.escape(w.get("title", ""))}</strong> '
                f'<span style="color:{_C["muted"]};">— {_inline_md(w.get("why", ""))}</span></div>'
                f'{desks}</td></tr>'
            )
        rows.append(f'<tr><td style="padding:0 28px;"><table role="presentation" width="100%" '
                    f'cellpadding="0" cellspacing="0" border="0">{"".join(items)}</table></td></tr>')
    if memos:
        rows.append(_section("DESK VIEWS"))
        items = []
        for m in memos:
            memo = m.get("memo")
            if not memo:
                items.append(
                    f'<tr><td style="padding:8px 0;border-top:1px solid {_C["rule"]};font-family:{_FONT};'
                    f'font-size:13px;color:{_C["muted"]};"><strong>{html.escape(m["name"])}</strong> — '
                    f'{html.escape(m["status"])}</td></tr>')
                continue
            checks = m.get("checks") or {}
            grade = grades.get(m["desk"], {}).get("grade")
            meta = (f'{_pill(memo["stance"], _C.get(memo["stance"], _C["info"]))}&nbsp;'
                    f'<span style="font-family:{_MONO};font-size:10px;color:{_C["muted"]};">'
                    f'{html.escape(memo["conviction"].upper())} CONVICTION'
                    f'{f" · GRADE {grade.upper()}" if grade else ""}'
                    f'{f" · {checks.get("verified", 0)} NUMBERS VERIFIED" if checks else ""}</span>')
            items.append(
                f'<tr><td style="padding:10px 0;border-top:1px solid {_C["rule"]};font-family:{_FONT};'
                f'font-size:14px;line-height:1.5;color:{_C["ink"]};">'
                f'<div style="font-weight:700;">{html.escape(m["name"])}</div>'
                f'<div style="margin:3px 0;">{meta}</div>'
                f'<div>{_inline_md(memo["headline"])}</div></td></tr>'
            )
        rows.append(f'<tr><td style="padding:0 28px;"><table role="presentation" width="100%" '
                    f'cellpadding="0" cellspacing="0" border="0">{"".join(items)}</table></td></tr>')
    if conflicts:
        rows.append(_section("WHERE THE DESKS DISAGREE"))
        for c in conflicts:
            rows.append(
                f'<tr><td style="padding:0 28px 12px 28px;font-family:{_FONT};font-size:14px;'
                f'line-height:1.5;color:{_C["ink"]};"><div style="font-family:{_MONO};font-size:10px;'
                f'color:{_C["mixed"]};letter-spacing:0.06em;">'
                f'{html.escape(" × ".join(c.get("desks") or []).upper())}</div>'
                f'{_inline_md(c.get("issue", ""))} <span style="color:{_C["muted"]};">— '
                f'{_inline_md(c.get("assessment", ""))}</span></td></tr>'
            )
    if settings.DASHBOARD_URL:
        url = html.escape(settings.DASHBOARD_URL.rstrip("/") + "/analyst", quote=True)
        rows.append(
            f'<tr><td style="padding:18px 28px 6px 28px;"><a href="{url}" style="display:inline-block;'
            f'background:{_C["accent"]};color:#111111;font-weight:700;font-family:{_MONO};font-size:12px;'
            f'letter-spacing:0.08em;text-decoration:none;padding:10px 16px;border-radius:3px;">'
            f'OPEN IN THE DASHBOARD →</a></td></tr>'
        )
    rows.append(
        f'<tr><td style="padding:18px 28px 24px 28px;font-family:{_FONT};font-size:11px;'
        f'line-height:1.5;color:{_C["muted"]};border-top:1px solid {_C["rule"]};">'
        f'Written by seven analyst desks and an evaluator ({html.escape(briefing.get("model") or "")}). '
        f'Every number a desk cited was checked against the database. Sent by your Situation '
        f'Monitor every Monday.</td></tr>'
    )
    preheader = html.escape((headline or regime)[:140])
    html_doc = (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="dark only"><meta name="supported-color-schemes" content="dark">'
        '<style>:root{color-scheme:dark only;supported-color-schemes:dark;}'
        f'body{{background:{_C["canvas"]} !important;color:{_C["ink"]};}}</style>'
        f'<title>{html.escape(subject)}</title></head>'
        f'<body bgcolor="{_C["canvas"]}" style="margin:0;padding:0;background:{_C["canvas"]};'
        f'color:{_C["ink"]};">'
        f'<div style="display:none;max-height:0;overflow:hidden;opacity:0;">{preheader}</div>'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        f'bgcolor="{_C["canvas"]}" style="background:{_C["canvas"]};"><tr><td align="center" '
        f'bgcolor="{_C["canvas"]}" style="padding:20px 10px;">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        f'bgcolor="{_C["card"]}" style="max-width:640px;background:{_C["card"]};border-radius:6px;'
        f'overflow:hidden;border:1px solid {_C["rule"]};">'
        f'{"".join(rows)}</table></td></tr></table></body></html>'
    )
    return subject, text, html_doc


# ── Delivery ────────────────────────────────────────────────────────────────

def _recipient() -> str:
    return (settings.BRIEFING_EMAIL_TO or settings.GMAIL_ADDRESS).strip()


def _smtp_send(msg: EmailMessage) -> None:
    with smtplib.SMTP(_SMTP_HOST, _SMTP_PORT, timeout=30) as smtp:
        smtp.starttls()
        smtp.login(settings.GMAIL_ADDRESS, settings.GMAIL_APP_PASSWORD)
        smtp.send_message(msg)


def send_briefing_email(briefing_id: str, force: bool = False) -> dict:
    """Email one briefing. → {"sent": bool, "reason": str}. Never raises."""
    if not (settings.GMAIL_ADDRESS and settings.GMAIL_APP_PASSWORD):
        return {"sent": False, "reason": "GMAIL_ADDRESS / GMAIL_APP_PASSWORD not set"}
    to = _recipient()
    if not to:
        return {"sent": False, "reason": "no recipient"}
    key = _SENT_KEY.format(id=briefing_id)
    if not force and db.get_meta(key):
        return {"sent": False, "reason": f"already sent at {db.get_meta(key)}"}
    briefing = db.get_briefing(briefing_id)
    if briefing is None:
        return {"sent": False, "reason": "briefing not found"}

    subject, text, html_doc = render_briefing_email(briefing)
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr(("TCRED Situation Monitor", settings.GMAIL_ADDRESS))
    msg["To"] = to
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(idstring=briefing_id, domain="situation-monitor.local")
    msg.set_content(text)
    msg.add_alternative(html_doc, subtype="html")

    for attempt in (1, 2):
        try:
            _smtp_send(msg)
            db.set_meta(key, datetime.now(_ET).isoformat(timespec="seconds"))
            logger.info("Briefing %s emailed", briefing_id)
            return {"sent": True, "reason": "ok"}
        except smtplib.SMTPAuthenticationError as e:
            logger.error("Briefing email: Gmail rejected the app password: %s", e)
            return {"sent": False, "reason": "Gmail authentication failed — check GMAIL_APP_PASSWORD"}
        except (smtplib.SMTPException, OSError) as e:
            logger.warning("Briefing email attempt %d failed: %s", attempt, e)
            if attempt == 1:
                time.sleep(20)
    return {"sent": False, "reason": "SMTP failed twice — see server log"}


def email_status(briefing_id: str) -> Optional[str]:
    return db.get_meta(_SENT_KEY.format(id=briefing_id))
