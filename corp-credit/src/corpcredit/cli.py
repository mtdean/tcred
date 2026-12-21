"""Command line: python -m corpcredit <command> or `corpcredit <command>` once installed."""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

from . import registry, storage
from .paths import LOGS, ensure_dirs
from .sources.base import RunContext


def _setup_logging(verbose: bool) -> None:
    ensure_dirs()
    fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    handlers = [logging.StreamHandler(sys.stderr), logging.FileHandler(LOGS / f"corpcredit-{datetime.now():%Y%m%d}.log")]
    from .paths import redact

    class _Redact(logging.Filter):
        def filter(self, record):  # credentials in URLs never reach the log files
            record.msg = redact(record.getMessage()); record.args = ()
            return True
    for h in handlers:
        h.addFilter(_Redact())
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, format=fmt, handlers=handlers)
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def _build_views_retry(tries: int = 3) -> None:
    for i in range(tries):
        try:
            storage.build_views()
            return
        except Exception as e:  # duckdb lock held by another process
            if i == tries - 1:
                raise
            logging.getLogger("corpcredit").warning("build_views failed (%s); retrying", e)
            time.sleep(5 * (i + 1))


def cmd_list(args):
    df = pd.DataFrame([s.describe() for s in registry.all_sources()])
    with pd.option_context("display.max_columns", None, "display.width", 250, "display.max_colwidth", 60):
        print(df.drop(columns=["url"]).to_string(index=False) if not df.empty else "(no sources registered)")


def cmd_update(args):
    names = args.sources or [s.name for s in registry.all_sources() if s.status == "active"]
    ctx = RunContext(force=args.force, fetch_only=args.fetch_only, transform_only=args.transform_only, limit_years=args.limit_years)
    results = []
    for name in names:
        src = registry.get(name)
        if src.requires_key and not os.environ.get(src.requires_key):
            print(f"skip {name}: set {src.requires_key} in .env", file=sys.stderr)
            results.append({"source": name, "status": "skipped-no-key"})
            continue
        if src.status == "planned" and name not in (args.sources or []):
            continue
        results.append(src.run(ctx))
    if not args.fetch_only:
        _build_views_retry()
    print(pd.DataFrame(results).to_string(index=False))
    if any(r["status"] == "error" for r in results):
        sys.exit(1)


def cmd_status(args):
    df = storage.table_stats()
    if df.empty:
        print("no data yet. run: corpcredit update")
        return
    print(df.to_string(index=False))
    print(f"\ntotal rows: {df.rows.sum():,}   size: {df.mb.sum():,.0f} MB")


def cmd_build_db(args):
    print("views:", ", ".join(storage.build_views()) or "(none)")


def cmd_sql(args):
    con = storage.connect(read_only=True)
    q = args.query if args.query != "-" else sys.stdin.read()
    df = con.execute(q).df()
    with pd.option_context("display.max_columns", None, "display.width", 250, "display.max_rows", args.max_rows):
        print(df.to_string(index=False) if not args.csv else df.to_csv(index=False))


def main(argv=None):
    p = argparse.ArgumentParser(prog="corpcredit", description="Corporate loan credit-performance data + loan-level portfolio Monte Carlo")
    p.add_argument("-v", "--verbose", action="store_true")
    sp = p.add_subparsers(dest="cmd", required=True)
    sp.add_parser("list", help="list data sources").set_defaults(fn=cmd_list)
    u = sp.add_parser("update", help="fetch + transform sources (default: all active)")
    u.add_argument("sources", nargs="*")
    u.add_argument("--force", action="store_true", help="refetch and rebuild from scratch")
    u.add_argument("--fetch-only", action="store_true")
    u.add_argument("--transform-only", action="store_true", help="rebuild parquet from already-downloaded raw files")
    u.add_argument("--limit-years", type=int, help="only the most recent N years (smoke tests)")
    u.set_defaults(fn=cmd_update)
    sp.add_parser("status", help="row counts per table/source").set_defaults(fn=cmd_status)
    sp.add_parser("build-db", help="rebuild DuckDB views over parquet").set_defaults(fn=cmd_build_db)
    q = sp.add_parser("sql", help="run SQL against the warehouse ('-' reads stdin)")
    q.add_argument("query"); q.add_argument("--csv", action="store_true"); q.add_argument("--max-rows", type=int, default=200)
    q.set_defaults(fn=cmd_sql)
    sm = sp.add_parser("simulate", help="loan-level portfolio Monte Carlo on a JSON tape (docs/tape.schema.json)")
    sm.add_argument("--tape", required=True)
    sm.add_argument("--scenario", default="base", help="base|ttc|current|current_mm|current_w<0-100> (%% weight on the BDC private-credit reading)|mild|adverse|severe (Fed DFAST-calibrated)|severe_agency (11%% SG default)|depression or a scenario .json")
    sm.add_argument("--sims", type=int, default=2000); sm.add_argument("--seed", type=int, default=7)
    sm.add_argument("--months", type=int, help="horizon (default: longest loan, max 120)")
    sm.add_argument("--t-df", type=float, default=None, help="Student-t copula degrees of freedom (default Gaussian)")
    sm.add_argument("--is-shift", type=float, default=0.0, help="importance sampling: shift the systematic factor by this many sd (e.g. 1.5) for sharper 99.9%% tails")
    sm.add_argument("--json"); sm.add_argument("--html")
    sm.add_argument("--all-defaults-hard", action="store_true", help="conservative: every default takes the full LGD draw (no soft / bad-PIK split, params.PIK_SPLIT)")
    sm.add_argument("--bad-pik-cutoff", type=float, default=None, help="desk setting: bad PIK = PIK marked below this (80|85|90|95; default 90) — sets the hard / soft split and middle-market level from `corpcredit pik`")
    sm.set_defaults(fn=cmd_simulate)
    sp.add_parser("calibrate", help="grounding checks on the loaded panels: SBA implied rho, SBA PD model AUC, severity").set_defaults(fn=cmd_calibrate)
    sp.add_parser("export-tcred", help="write data/dashboard_export/tcred_series.json for the situation monitor (TCRED) plugin").set_defaults(fn=cmd_export_tcred)
    sp.add_parser("entities", help="rebuild entity_xref: one entity_id per borrower across sources (models/entity.py)").set_defaults(fn=cmd_entities)
    lk = sp.add_parser("lookup", help="everything on one borrower: matches, holder marks, events, covenants, fundamentals, ratings")
    lk.add_argument("name", nargs="?"); lk.add_argument("--cik"); lk.add_argument("--entity", help="pin an entity_id from the match list")
    lk.add_argument("--json", help="write the full result to this path")
    lk.set_defaults(fn=cmd_lookup)
    wl = sp.add_parser("watchlist", help="check the desk's names (data/watchlist.csv) for new events, marks, non-accruals -> data/dashboard_export/watchlist.json")
    wl.add_argument("--file", default=None); wl.add_argument("--since-days", type=int, default=35)
    wl.set_defaults(fn=cmd_watchlist)
    cp = sp.add_parser("comps", help="comparable private-credit loans (BDC): spreads, marks, PIK / non-accrual, realised 8-quarter non-accrual")
    cp.add_argument("--sector", help="software | it_services | healthcare | business_services | consumer_services | consumer_products | industrials | financial | insurance | transport | chemicals_materials | energy | media_telecom | real_estate | auto | government | other")
    cp.add_argument("--lien", choices=["first", "second", "unsecured", "subordinated"]); cp.add_argument("--facility", help="term_loan | revolver | ddtl | unitranche | second_lien")
    cp.add_argument("--spread", type=float, help="your spread, bps"); cp.add_argument("--size", type=float, help="borrower size proxy, $m")
    cp.add_argument("-n", type=int, default=20); cp.add_argument("--json")
    cp.set_defaults(fn=cmd_comps)
    sp.add_parser("backtest", help="engine PD vs realised 4-quarter default on BDC positions (TTC / PIT, by year and mark × PIK) -> docs/backtest.md").set_defaults(fn=cmd_backtest)
    sp.add_parser("pik", help="good vs bad PIK study on BDC positions: hard / broad default rates, PIK outcomes -> data/parquet/models/pik_study.json").set_defaults(fn=cmd_pik)
    sp.add_parser("priors", help="engine priors vs public evidence -> docs/priors_evidence.md, data/parquet/models/priors_evidence.json").set_defaults(fn=cmd_priors)
    sp.add_parser("data-dictionary", help="regenerate docs/data_dictionary.md (fields, fill rates, codes, extra keys per table and source)").set_defaults(fn=cmd_data_dictionary)
    sp.add_parser("source-reference", help="regenerate docs/source_reference.md (one card per source: endpoints, keys, tables, rows, raw archive, last runs, docstring)").set_defaults(fn=cmd_source_reference)
    sp.add_parser("mslp-match", help="match Main Street Lending Program borrowers to bankruptcy filings (CourtListener + EDGAR) -> default labels").set_defaults(fn=cmd_mslp_match)
    db = sp.add_parser("dashboard", help="build dashboards/corp_monitor.html (credit cycle, loan-fund stress, SBA, revolvers, 8-K events)")
    db.add_argument("--out"); db.set_defaults(fn=cmd_dashboard)
    ds = sp.add_parser("distributions", help="distribution study: PD by characteristic (SBA, N-PORT, BDC), seasoning, LGD mixture fits, systematic-factor shape, revolver utilisation")
    ds.add_argument("--html"); ds.set_defaults(fn=cmd_distributions)
    ti = sp.add_parser("tape", help="desk tape tools: `tape import <file> --map config/tape_map.json --out tape.json`")
    tis = ti.add_subparsers(dest="tape_cmd", required=True)
    tim = tis.add_parser("import", help="convert a CSV / Parquet / Excel export into a tape JSON via a SchemaMap")
    tim.add_argument("file"); tim.add_argument("--map", required=True); tim.add_argument("--out", required=True); tim.add_argument("--sheet")
    tim.set_defaults(fn=cmd_tape_import)
    tck = tis.add_parser("check", help="what the engine will assume for a tape: field fill, PD source per loan, defaults applied, problems, public-data matches")
    tck.add_argument("file", help="tape JSON, or a desk export with --map"); tck.add_argument("--map"); tck.add_argument("--sheet")
    tck.add_argument("--no-public", action="store_true", help="skip the warehouse lookup of tape borrowers"); tck.add_argument("--json")
    tck.set_defaults(fn=cmd_tape_check)
    op = sp.add_parser("onepager", help="one-page committee summary: scenario table (base / ttc / adverse / severe / severe all-hard), ES contributors, data quality, assumptions")
    op.add_argument("--tape", required=True); op.add_argument("--html", required=True); op.add_argument("--json"); op.add_argument("--title")
    op.add_argument("--sims", type=int, default=2000); op.add_argument("--seed", type=int, default=7)
    op.add_argument("--no-settings", action="store_true", help="skip the desk-settings slider grid (20 extra current-cycle runs)")
    op.set_defaults(fn=cmd_onepager)
    ms = sp.add_parser("macro-scenarios", help="macrobot macro scenario paths (Fed baseline / severely adverse) -> Z-path scenario files in data/scenarios/ for `simulate --scenario <file>`")
    ms.add_argument("--input", help="macrobot scenario_paths_for_corpcredit.json (default: $MACROBOT_SCENARIOS or ../macro-research/data/forecasts/)")
    ms.set_defaults(fn=cmd_macro_scenarios)
    dr = sp.add_parser("doctor", help="readiness check: python, packages, keys (not printed), proxy, network to every source host, data, archives, schedule, links")
    dr.add_argument("--offline", action="store_true", help="skip the network checks"); dr.set_defaults(fn=cmd_doctor)
    sp.add_parser("export-dashboard", help="write the monitor's series, watchlists and alert board as JSON datasets (data/dashboard_export/)").set_defaults(fn=cmd_export_dashboard)
    sp.add_parser("nowcast", help="systematic credit factor Z_t: default-implied + indicator composite, history and projection").set_defaults(fn=cmd_nowcast)
    args = p.parse_args(argv)
    _setup_logging(args.verbose)
    args.fn(args)


if __name__ == "__main__":
    main()


def cmd_simulate(args):
    import json as _json
    from .models import metrics, scenarios
    from .models.params import ParameterSet
    from .models.simulate import simulate
    from .models.tape import load_tape
    tape = load_tape(args.tape)
    con = None
    try:
        con = storage.connect(read_only=True)
    except Exception:
        pass
    params = ParameterSet.default(con)
    params.pik_split = not args.all_defaults_hard
    if args.bad_pik_cutoff is not None:
        params.apply_bad_pik_cutoff(args.bad_pik_cutoff)
    if con is not None:
        con.close()
    T = args.months or min(int(tape.loans.term_months.max()), 120)
    if args.scenario.endswith(".json"):
        sc = scenarios.from_json(_json.loads(open(args.scenario).read()), T)
    else:
        sc = scenarios.named(args.scenario, T)
    t0 = time.time()
    res = simulate(tape, params, sc, sims=args.sims, seed=args.seed, horizon_months=T, t_copula_df=args.t_df, is_shift=args.is_shift)
    out = metrics.summarize(res)
    out["parameters"] = params.provenance()
    out["tape"] = tape.summary()
    out["seconds"] = round(time.time() - t0, 1)
    if args.json:
        with open(args.json, "w") as f:
            _json.dump(out, f, indent=1, default=str)
    if args.html:
        from .models import report
        report.write_html(out, res, args.html)
    print(metrics_text(out))


def metrics_text(o: dict) -> str:
    l, d, r, dv = o["loss"], o["defaults"], o["returns"], o["diversification"]
    lines = [f"scenario {o['scenario']}  loans {dv['loans']}  exposure {o['exposure']/1e6:,.1f}mm  horizon {o['months']}m  sims {o['sims']}" + (f"  IS ess {o['effective_sample_size']:.0f}" if o.get('importance_sampling') else "") + f"  ({o.get('seconds','?')}s)",
             f"EL {l['expected_pct']:.2%} of exposure ({l['annualized_loss_rate_pct']:.2%} p.a.)   UL(sd) {l['unexpected_sd_pct']:.2%}   P(no loss) {l['p_zero_loss']:.1%}",
             f"VaR 95/99/99.9: {l['var_pct']['95']:.2%} / {l['var_pct']['99']:.2%} / {l['var_pct']['99.9']:.2%}    ES 99: {l['es_pct']['99']:.2%}",
             f"defaults: expected {d['expected_count']:.1f} ({d['cum_default_rate_pct']['mean']:.1%} of loans over horizon, {d['annualized_default_rate_pct']:.2%} p.a.); p99 {d['cum_default_rate_pct']['p99']:.1%}",
             f"IRR mean {r['irr']['mean']:.2%}  p5 {r['irr']['p5']:.2%}  p50 {r['irr']['p50']:.2%}  p95 {r['irr']['p95']:.2%}   P(IRR<0) {r['irr']['p_negative']:.1%}   cash multiple {r['total_cash_multiple']['mean']:.3f}x",
             f"diversification: effective borrowers {dv['effective_n_borrowers']:.1f} of {dv['borrower_groups']}, effective industries {dv['effective_n_industries']:.1f}, top-5 share {dv['top5_share']:.1%}, UL vs independent {dv['ul_vs_independent']:.2f}x, ES99 top-10 contributors {dv['es99_top10_contributors_share']:.1%}"]
    return "\n".join(lines)


def cmd_nowcast(args):
    from .models import nowcast
    con = storage.connect(read_only=True)
    df = nowcast.build(con)
    con.close()
    p = nowcast.save(df)
    _build_views_retry()
    print(nowcast.summary_text(df))
    print(f"-> {p}")


def cmd_export_tcred(args):
    from .models import tcred_export
    con = storage.connect(read_only=True)
    p = tcred_export.build(con)
    con.close()
    print(f"-> {p}")


def cmd_entities(args):
    from .models import entity
    con = storage.connect(read_only=True)
    x = entity.build(con)
    con.close()
    storage.build_views()
    s = entity.summary(x)
    print(f"{s['rows']:,} names -> {s['entities']:,} entities; {s['entities_in_2plus_sources']:,} in 2+ sources; {s['with_cik']:,} with a CIK")
    for k, v in s["overlap"].items():
        print(f"  {k:<11} shared with: " + ", ".join(f"{a} {b:,}" for a, b in sorted(v.items(), key=lambda kv: -kv[1]) if b)[:300])
    print(f"-> {entity.OUT}")


def cmd_lookup(args):
    from .models import lookup
    if not (args.name or args.cik or args.entity):
        raise SystemExit("give a name, --cik or --entity")
    con = storage.connect(read_only=True)
    d = lookup.lookup(con, args.name, cik=args.cik, entity=args.entity)
    con.close()
    print(lookup.format_text(d))
    if args.json:
        Path(args.json).write_text(json.dumps(d, indent=1, default=str))
        print(f"-> {args.json}")


def cmd_watchlist(args):
    from .models import lookup
    path = Path(args.file) if args.file else lookup.WATCHLIST
    if not path.exists():
        raise SystemExit(f"no watchlist at {path} (format: examples/watchlist_example.csv)")
    con = storage.connect(read_only=True)
    doc = lookup.run_watchlist(con, path, args.since_days)
    con.close()
    print(f"{doc['n_names']} names since {doc['since']}: {doc['n_alerts']}")
    for n in doc["names"]:
        for a in n["alerts"]:
            print(f"  [{a['severity']:<8}] {n['name']}: {a['text']}")
    print(f"-> {lookup.WATCH_OUT}")


def cmd_comps(args):
    from .models import comps
    con = storage.connect(read_only=True)
    d = comps.comps(con, args.sector, args.lien, args.facility, args.spread, args.size, args.n)
    con.close()
    print(comps.format_text(d))
    if args.json:
        Path(args.json).write_text(json.dumps(d, indent=1, default=str))
        print(f"-> {args.json}")


def cmd_backtest(args):
    from .models import backtest
    con = storage.connect(read_only=True)
    d = backtest.build(con)
    con.close()
    for r in d["by_year"]:
        print(f"{r['year']:>5}  n {int(r['n']):>7,}  hard: TTC {r['pred_hard_ttc']:.2%} PIT {r['pred_hard_pit']:.2%} real {r['real_hard']:.2%}   "
              f"broad: TTC {r['pred_broad_ttc']:.2%} PIT {r['pred_broad_pit']:.2%} real {r['real_broad']:.2%}")
    print(f"AUC (hard): {d['auc_hard']}  -> {backtest.OUT_MD}")


def cmd_pik(args):
    from .models import pik
    con = storage.connect(read_only=True)
    d = pik.build(con)
    con.close()
    for r in d["rates"]:
        print(f"{r['year']:>5}  hard {r['hard_annual']:.2%}  broad {r['broad_annual']:.2%}  (n {r['n_hard']:,})")
    print("threshold sensitivity:", d["threshold_sensitivity"])
    print("engine split:", d["engine"])
    print(f"-> {pik.OUT}")


def cmd_priors(args):
    from .models import priors
    con = storage.connect(read_only=True)
    doc = priors.build(con)
    con.close()
    for r in doc["rows"]:
        print(f"{r['prior']:<42} engine {r['engine'] if r['engine'] is not None else '':<7} evidence {r['evidence']:<7} n {r['n']:<7} {r['verdict']}")
    print(f"-> {priors.OUT_MD}")


def cmd_data_dictionary(args):
    from . import datadict
    con = storage.connect(read_only=True)
    p = datadict.build(con)
    con.close()
    print(f"-> {p}")


def cmd_source_reference(args):
    from . import source_reference
    print(f"-> {source_reference.build()}")


def cmd_mslp_match(args):
    import json as _json
    from .models import mslp_match
    from .paths import PARQUET
    con = storage.connect(read_only=True)
    o = mslp_match.run(con)
    con.close()
    ev = mslp_match.to_events(o)
    storage.clear_source("credit_events", "mslp_match")
    if len(ev):
        storage.write_table("credit_events", "mslp_match", ev)
    _build_views_retry()
    o.pop("_accepted", None)
    mdir = PARQUET / "models"; mdir.mkdir(parents=True, exist_ok=True)
    (mdir / "mslp_match.json").write_text(_json.dumps(o, indent=1, default=str))
    print(mslp_match.summary_text(o))


def cmd_calibrate(args):
    import json as _json
    from .models import calibrate
    con = storage.connect(read_only=True)
    out = calibrate.run_all(con)
    con.close()
    from .paths import PARQUET
    mdir = PARQUET / "models"; mdir.mkdir(parents=True, exist_ok=True)
    (mdir / "calibration_sba.json").write_text(_json.dumps(out, indent=1, default=str))
    print(calibrate.summary_text(out))


def cmd_dashboard(args):
    from .models import dashboard
    con = storage.connect(read_only=True)
    p = dashboard.build(con, args.out)
    con.close()
    print(f"-> {p}")


def cmd_distributions(args):
    from .models import distributions
    con = storage.connect(read_only=True)
    res = distributions.run_all(con)
    con.close()
    p = distributions.save(res)
    _build_views_retry()
    print(distributions.summary_text(res))
    if args.html:
        from .models import dist_report
        dist_report.write_html(res, args.html)
        print(f"-> {args.html}")
    print(f"-> {p}")


def cmd_tape_import(args):
    import json as _json
    from pathlib import Path as _P
    from .models.tape_import import build_tape
    doc = build_tape(_P(args.file), _P(args.map), args.sheet)
    _P(args.out).write_text(_json.dumps(doc, indent=1, default=str))
    L = doc["loans"]
    print(f"{len(L)} loans -> {args.out}  (par {sum(l['par'] for l in L)/1e6:,.1f}mm; {sum(1 for l in L if 'financials' in l)} with financials, {sum(1 for l in L if l.get('rating')) } rated)")


def cmd_tape_check(args):
    from .models import tape_check
    from .models.tape import load_tape, tape_from_dict
    if args.map:
        from .models.tape_import import build_tape
        tape = tape_from_dict(build_tape(Path(args.file), Path(args.map), args.sheet))
    else:
        tape = load_tape(args.file)
    con = None if args.no_public else storage.connect(read_only=True)
    d = tape_check.check(tape, con)
    if con is not None:
        con.close()
    print(tape_check.format_text(d))
    if args.json:
        Path(args.json).write_text(json.dumps(d, indent=1, default=str))
        print(f"-> {args.json}")


def cmd_onepager(args):
    from .models import onepager
    from .models.tape import load_tape
    tape = load_tape(args.tape)
    con = storage.connect(read_only=True)
    t0 = time.time()
    doc = onepager.build(tape, con, sims=args.sims, seed=args.seed, settings=not args.no_settings)
    con.close()
    p = onepager.write_html(doc, args.html, args.title)
    for r in doc["scenarios"]:
        print(f"{r['scenario']:<28} loss/yr {r['loss_rate_pa']:.2%}  9Q {r['loss_9q']:.2%}  ES99 {r['es99']:.1%}  default/yr {r['default_pa_broad']:.2%} (hard {r['default_pa_hard']:.2%})  IRR p50 {r['irr_p50']:.1%}")
    if args.json:
        Path(args.json).write_text(json.dumps(doc, indent=1, default=str))
    print(f"-> {p}  ({time.time() - t0:.0f}s)")


def cmd_macro_scenarios(args):
    from .models import macro_scenarios
    con = storage.connect(read_only=True)
    s = macro_scenarios.run(con, Path(args.input) if args.input else None)
    con.close()
    m = s["mapping"]
    print(f"mapping ({m['sample']}, n {m['n']}, R2 {m['r2']:.2f}): Z = {m['const']:+.3f} {m['du4']:+.3f}*dU4q {m['spread']:+.3f}*spread")
    for x in s["scenarios"]:
        print(f"{x['name']:<36} trough Z {x['trough']:+.2f} ({x['trough_quarter']})  -> {x['file']}")
    print(f"engine DFAST-calibrated severe trough: {s['dfast_calibrated_trough_z']:+.2f}")


def cmd_doctor(args):
    from . import doctor
    rows = doctor.run(network=not args.offline)
    print(doctor.format_text(rows))
    if any(r["status"] == "FAIL" for r in rows):
        raise SystemExit(1)


def cmd_export_dashboard(args):
    from .models import dashboard_export
    con = storage.connect(read_only=True)
    m = dashboard_export.export(con)
    con.close()
    for k, v in m.items():
        print(f"{k:24s} {v.get('rows', v.get('error'))}")
    print(f"-> {dashboard_export.OUT}")
