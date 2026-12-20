# Moving corp-credit to the work computer: first-day checklist

Everything here is in the repo except three things that must be carried by hand: the **data** (snapshot), the **keys** (`.env`), and
the **desk's names** (`data/watchlist.csv`, if one was started). `docs/HANDOFF.md` is the to-do list once it runs. To understand the system first, read
`docs/ARCHITECTURE.md`, then `docs/source_reference.md` (one card per source).

## On the old machine (just before the move)

1. `git status` clean and pushed (or copy the repo folder).
2. Data snapshot — the CourtListener case pulls and the daily ETF / CLO holdings archive **cannot be re-downloaded**:
   ```
   zsh scripts/snapshot.sh full /Volumes/<drive>      # ~21 GB, safest
   zsh scripts/snapshot.sh core ~/Desktop             # ~0.7 GB: parquet + irreplaceable archives; first update re-downloads ~20 GB
   ```
   It writes the tarball, a `.sha256`, and `corpcredit-status-<date>.txt` (rows per table / source) to compare after restore.
3. Note the keys to re-enter (do not e-mail them): `FRED_API_KEY`, `COURTLISTENER_TOKEN`, and the SEC user agent (firm name + work
   e-mail on the new machine).
4. Copy `data/watchlist.csv` if it exists (desk names — handle as confidential).
5. Optional: `launchctl unload ~/Library/LaunchAgents/com.corpcredit.update.plist` so two machines do not both spend the CourtListener budget.

## On the work computer

1. Python 3.11+; clone the repo (`git clone git@github.com:mtdean/corp-credit.git`, private — needs access from the work machine, else copy the folder); `python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"` (behind a proxy: set `HTTPS_PROXY`,
   and `REQUESTS_CA_BUNDLE` / `PIP_CERT` to the firm's root CA bundle first).
2. `cp .env.example .env`, fill the keys, `chmod 600 .env`. `SEC_USER_AGENT` must include a contact e-mail.
3. Restore data **before any `corpcredit update`**: `tar xzf corpcredit-data-<mode>-<date>.tar.gz` in the repo root, check the
   `.sha256`, then `.venv/bin/corpcredit build-db`.
4. `.venv/bin/corpcredit doctor` — fix every FAIL. Network FAILs mean a blocked host: ask IT to allow it, or accept that those sources
   only update elsewhere. Compare `corpcredit status` with the snapshot's status file.
5. `.venv/bin/pytest -q` (97 tests at the move).
6. Core restore only: `.venv/bin/corpcredit update` once and let it finish (hours; N-PORT is the long pole).
7. Daily job: `zsh scripts/install_launchd.sh` (macOS; elsewhere run `scripts/update.sh` from cron / Task Scheduler at 02:30). It runs
   only while the machine is awake — an always-on box is better.
8. Situation monitor: copy `situation-monitor/plugins/corpcredit.py` and the scorecard edit in `backend/data/scorecard.py`; set
   `CORPCREDIT_EXPORT` in its `.env` if the repos are not siblings; restart it.
9. Watchlist: put the desk's obligors in `data/watchlist.csv`; run `corpcredit lookup "<name>"` for each and pin the right `entity_id`.
10. First real tape: export → map (copy `config/tape_map.example.json`) → `corpcredit tape check` → fix → `corpcredit tape import` →
    `corpcredit onepager`. Then work `docs/HANDOFF.md` top to bottom (desk questions: bad-PIK cut-off, `current` vs `current_mm`,
    one-pager contents, internal grade map, the desk's own default / amendment history).

## Security notes

* Never commit `.env`, tapes, or `data/` (all git-ignored; git-secrets runs on commit). Keep tapes under `data/`.
* Logs and `data/runs.jsonl` redact credentials in URLs (`paths.redact`) — they still travel with a full snapshot, so treat the
  snapshot as internal.
* The CourtListener budget (5/min, 50/h, 125/day) is per account: run `courtlistener_cases` on one machine only.
