# Operating the dashboard

Day-to-day detail the README leaves out. Feeds, backfills, the SIFMA drop folder and the nightly store
backups belong to the data service: see [`../../tcred-data/README.md`](../../tcred-data/README.md).

## Digests

The Home digest summarises the last 24 hours of scored news (score ≥ 4) with the market and macro
context. The seven desks write it (Opus); if the desk layer fails, a plain single-call digest (Sonnet)
goes out instead, so the morning push never misses. Digests are kept per US/Eastern day and session
(AM before noon, PM after), and the panel's date menu browses the archive. The scheduled run is
`daily_brief` (07:05); GENERATE on the panel writes one on demand.

## Briefings, desks and the analyst chat

The weekly briefing (`weekly_briefing`, Monday 07:30, about $1.40) runs seven desks over the full
period, then an evaluator that reconciles them and raises watch items. It is saved to `briefings`,
shown on the Analyst page and emailed when `GMAIL_ADDRESS`/`GMAIL_APP_PASSWORD` are set (recipient
`BRIEFING_EMAIL_TO`, else the Gmail address). A new or escalated warn-level watch item can also push,
through the `desk_new_warning` rule in `config/alerts.yaml`. GENERATE on the Analyst page runs one
on demand.

The chat on the Analyst page answers against the saved briefing and can call read-only tools (indicator
history, ABS spread series, BDC summaries and sectors, recent filings). The briefing and tool list are
prompt-cached, so each turn pays mostly for the new message. Chat history lives in the page only:
reloading starts a new conversation.

## Watchlists

A watchlist is one keyword or regular expression matched across news, EDGAR filings and regulatory
items, with optional filters (news categories, EDGAR asset classes and form types, agencies). Each list
remembers when you last opened it, so the sidebar can flag new matches. The morning push can append new
matches from the last 24 hours (`watchlist_hits` in `config/dashboard.yaml`), after a short Claude check
that a match really is the entity you meant (`watchlist_verify`).

## Alerts

`config/alerts.yaml` is the control surface: one rule per condition (metric thresholds and moves,
BDC sector mark drops, desk warnings, dead feeds, failing jobs), each with `enabled`, `cooldown_hours` and a priority. Quiet hours (22:00–06:59 local by
default) and a cap of 5 pushes per rolling 24 hours apply to every push; a condition still true after quiet hours fires on the next
hourly check. Pushes go through [ntfy](https://ntfy.sh): install the app, subscribe to an unguessable
topic and set `NTFY_TOPIC` in `.env`. Without it, alerts are evaluated and logged but nothing is sent.

## Missed runs

The digest and the briefing run late rather than being skipped when the Mac was asleep or the server
was down at their time: a check at startup and every minute re-runs a missed job once, inside its
`catch_up_hours` window (`config/dashboard.yaml`). A run that failed on its own is not retried, so a
broken job can't spend tokens every minute; a run cut off by a restart is. The window for the digest is
4 hours so a late digest is still filed as the AM one.

## Static snapshot (gh-pages)

`com.situationmonitor.publish` runs `scripts/publish_gh_pages.sh` daily at 07:00: it snapshots the API
responses (`scripts/snapshot_api.py`), builds the frontend in static mode (no Lookup, no refresh
buttons) and commits it to the `gh-pages` branch from a worktree in
`~/.local/share/situation-monitor/gh-pages`. Log: `logs/publish.log`.

## Troubleshooting

| symptom | look at |
|---|---|
| page loads but panels are empty | the DATA chip (status bar): is the data service up, is the store valid, are hand-offs fresh? `curl 127.0.0.1:8001/health` |
| REFRESH does nothing / errors | the data service: `launchctl kickstart -k gui/$(id -u)/com.tcred.data`, log `../tcred-data/logs/data.log` |
| server down after a change | `logs/server.err.log`; restart with `launchctl kickstart -k gui/$(id -u)/com.situationmonitor.server` (don't `kill` it: launchd owns it) |
| a series shows stale | the freshness chip's tooltip has its last date; check the series' publication rhythm before assuming a fetch failure |
| digest or briefing didn't arrive | job history in the DATA modal (`daily_brief`, `weekly_briefing`, `catch-up` runs); `logs/monitor.log` |
| everything checks out but numbers look odd | `python -m handoffs` from any project venv shows every hand-off's age and contract status |
