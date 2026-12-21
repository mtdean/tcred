"""tcred-data command line.

    tcred-data serve                    # scheduler + control API (what launchd runs)
    tcred-data run <job_id>             # run one ingest job now, in this process (recorded in job_runs)
    tcred-data action <name> [k=v ...]  # run one refresh action, print its JSON
    tcred-data jobs                     # list job ids and actions
    tcred-data init-db                  # create / upgrade the store schema
    tcred-data catalog                  # rewrite the source catalog the dashboard reads
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys


def _coerce(v: str):
    for cast in (int, float):
        try:
            return cast(v)
        except ValueError:
            pass
    return v


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tcred-data", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve")
    r = sub.add_parser("run")
    r.add_argument("job_id")
    a = sub.add_parser("action")
    a.add_argument("name")
    a.add_argument("params", nargs="*", help="key=value")
    sub.add_parser("jobs")
    sub.add_parser("init-db")
    sub.add_parser("catalog")
    args = ap.parse_args(argv)

    if args.cmd == "serve":
        from tcreddata.service import serve
        serve()
        return 0
    if args.cmd == "init-db":
        from tcreddata.config import settings
        from tcreddata.store import init_db
        init_db()
        print(f"store ready: {settings.DB_PATH}")
        return 0
    if args.cmd == "catalog":
        from tcreddata.sources import publish_catalog
        print(f"{publish_catalog()} sources published")
        return 0
    if args.cmd == "jobs":
        from tcreddata.actions import ACTIONS
        from tcreddata.manual_jobs import MANUAL_JOBS
        print("jobs:    " + " ".join(sorted(MANUAL_JOBS)))
        print("actions: " + " ".join(sorted(ACTIONS)))
        return 0
    if args.cmd == "run":
        import inspect

        from tcreddata import scheduler as sched
        from tcreddata.manual_jobs import MANUAL_JOBS
        if args.job_id not in MANUAL_JOBS:
            print(f"unknown job {args.job_id!r}; known: {', '.join(sorted(MANUAL_JOBS))}", file=sys.stderr)
            return 2
        fn = sched._instrument(args.job_id, MANUAL_JOBS[args.job_id], triggered_by="cli")
        result = asyncio.run(fn()) if inspect.iscoroutinefunction(fn) else fn()
        print(json.dumps({"job_id": args.job_id, "result": result}))
        return 0 if result is not None else 1
    if args.cmd == "action":
        from tcreddata.actions import ACTIONS, run_action
        if args.name not in ACTIONS:
            print(f"unknown action {args.name!r}; known: {', '.join(sorted(ACTIONS))}", file=sys.stderr)
            return 2
        params = dict(p.split("=", 1) for p in args.params)
        print(json.dumps(asyncio.run(run_action(args.name, {k: _coerce(v) for k, v in params.items()})),
                         default=str, indent=1))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
