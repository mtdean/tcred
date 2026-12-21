"""`python -m handoffs [--json]` — every hand-off's location, age, schema and problems.

Exit status 1 when any hand-off is missing or invalid (stale alone exits 0), so it can gate a script.
"""
from __future__ import annotations

import json
import sys

from handoffs.status import status_all


def main(argv: list[str]) -> int:
    rows = status_all()
    if "--json" in argv:
        print(json.dumps(rows, indent=2))
    else:
        for r in rows:
            age = f"{r['age_days']}d old" if r["age_days"] is not None else "age ?"
            print(f"{r['status'].upper():8} {r['name']:18} {r['producer']} → {', '.join(r['consumers'])}")
            print(f"         {r['path']}  ·  {age} (max {r['max_age_days']}d)  ·  schema {r['schema'] or '?'}")
            for p in r["problems"]:
                print(f"         ! {p}")
    return 1 if any(r["status"] in ("missing", "invalid") for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
