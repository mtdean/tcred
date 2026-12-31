"""
backend/data/desk_engine.py — run the analyst desks and the evaluator.

    run_desk_layer(surface, lens)
        1. builds each desk's context (data/desks.py) — news routed once per run
        2. runs every non-quiet desk in parallel → structured memo (JSON schema)
        3. verifies every number a desk cites against the metrics table
        4. the evaluator reads all memos + the verification report, flags
           conflicts and unsupported claims, grades the desks, and writes the
           narrative + watch list
        5. persists the run (desk_runs / desk_memos)

    ask_desk(desk_id, question)
        one desk answers a question with its own period context and tools —
        the Analyst chat's evaluator calls this on demand.

Models: Claude Opus 5.5 throughout (desks at effort=medium, evaluator high),
adaptive thinking, server-side refusal fallback (`fallbacks: "default"`).
"""

from __future__ import annotations

import json
import logging
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

import anthropic

from cache import db
from config import settings
from data.desks import DESK_BY_ID, DESKS, Desk, build_context, is_quiet, route_articles

logger = logging.getLogger(__name__)

MODEL = "claude-opus-5-5"
DESK_EFFORT = "medium"
EVALUATOR_EFFORT = "high"
_BETAS = ["server-side-fallback-2026-07-01"]
_MAX_TOKENS = 32000


class DeskError(Exception):
    """The desk layer could not produce an output (no key, every desk failed…)."""


def _client() -> anthropic.Anthropic:
    if not settings.ANTHROPIC_API_KEY:
        raise DeskError("ANTHROPIC_API_KEY not set — cannot run the analyst desks.")
    return anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)


# ── Schemas ─────────────────────────────────────────────────────────────────

_EVIDENCE = {
    "type": "object",
    "properties": {
        "series_id": {"type": "string", "description": "metric series id from the context, or '' for non-series facts (news, deals)"},
        "kind": {"type": "string", "enum": ["level", "change_1m", "change_3m", "change_1y", "percentile_5y", "percentile_since_1990", "other"]},
        "value": {"type": ["number", "null"]},
        "date": {"type": "string", "description": "observation date of the value, YYYY-MM-DD, or ''"},
        "note": {"type": "string"},
    },
    "required": ["series_id", "kind", "value", "date", "note"],
    "additionalProperties": False,
}
_WATCH = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "severity": {"type": "string", "enum": ["info", "watch", "warn"]},
        "why": {"type": "string"},
    },
    "required": ["title", "severity", "why"],
    "additionalProperties": False,
}
MEMO_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string", "description": "one sentence: the desk's call"},
        "stance": {"type": "string", "enum": ["improving", "stable", "deteriorating", "mixed"]},
        "conviction": {"type": "string", "enum": ["low", "medium", "high"]},
        "summary": {"type": "string", "description": "2-4 sentences of analysis: the call, the reason, the implication"},
        "key_points": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "point": {"type": "string", "description": "observation + why it matters (mechanism and implication), 1-2 sentences"},
                    "importance": {"type": "string", "enum": ["high", "medium", "low"]},
                    "evidence": {"type": "array", "items": _EVIDENCE},
                },
                "required": ["point", "importance", "evidence"],
                "additionalProperties": False,
            },
        },
        "watch_items": {"type": "array", "items": _WATCH},
        "questions_for_other_desks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"desk": {"type": "string"}, "question": {"type": "string"}},
                "required": ["desk", "question"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["headline", "stance", "conviction", "summary", "key_points", "watch_items",
                 "questions_for_other_desks"],
    "additionalProperties": False,
}
EVALUATION_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "regime_read": {"type": "string", "description": "one sentence on the overall regime"},
        "narrative_md": {"type": "string"},
        "watch_items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    **_WATCH["properties"],
                    "desks": {"type": "array", "items": {"type": "string"}},
                    "status": {"type": "string", "enum": ["new", "continuing", "escalated"],
                               "description": "vs the previous watch lists"},
                },
                "required": ["title", "severity", "why", "desks", "status"],
                "additionalProperties": False,
            },
        },
        "conflicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "desks": {"type": "array", "items": {"type": "string"}},
                    "issue": {"type": "string"},
                    "assessment": {"type": "string"},
                },
                "required": ["desks", "issue", "assessment"],
                "additionalProperties": False,
            },
        },
        "desk_grades": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "desk": {"type": "string"},
                    "grade": {"type": "string", "enum": ["strong", "adequate", "weak"]},
                    "note": {"type": "string"},
                },
                "required": ["desk", "grade", "note"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["headline", "regime_read", "narrative_md", "watch_items", "conflicts", "desk_grades"],
    "additionalProperties": False,
}


# ── Prompts ─────────────────────────────────────────────────────────────────

_DESK_BASE = """You are the {name} desk on a macro, credit and asset-based-finance research team. The reader is an experienced ABF investor who knows the jargon; the team's evaluator will merge your memo with six other desks into one narrative.

Your mandate: {mandate}

You receive your desk's data as JSON: series briefs (value, date, changes over 1m/3m/1y, pctl_5y = percentile of the last five years), domain blocks, and the news routed to your desk. Write a memo that makes a call, not a recap: what is changing, why it is happening, what it means for credit and ABF, and how sure you are. Think like an analyst briefing a portfolio manager, not a data terminal: a number earns its place only when it supports an argument. Each key point is an observation plus its "so what" — the mechanism behind it and the implication for spreads, collateral performance, funding or positioning — written as one or two connected sentences, not a stack of figures. Prefer one well-chosen number with context (versus history, trend or expectations) over three bare prints.

Evidence rules — these are checked by code:
- Every key point cites evidence. For a series in the context use its exact `id` as series_id, the `date` shown, and the value exactly as shown; set kind to level, change_1m, change_3m, change_1y or percentile_5y to match the field you quote. Global-overview `pctl` values are percentiles since 1990, not 5y — cite them as percentile_since_1990.
- Facts from news, deals or domain blocks that have no series id use series_id "" and kind "other", with the source in note.
- Never invent a number. If the data is thin or stale, say so and lower your conviction.

Street view: when the context has `street_vs_models`, it holds what professional forecasters and the market expect (surveys, options pricing) beside our own models for the same question. Use it to frame your call against consensus: say where you agree with the street, where you differ and why, and which side a surprise would hurt. A wide gap between our models and the street is a finding in itself — judge who is more likely wrong, and discount surveys with a high age_days. Cite a street or model read by its `id`, `date` and `value` with kind "level".

Positioning: `POS_*` series are CFTC futures positions (net long as a percent of open interest; LEV = leveraged funds, AM = asset managers). They show what investors hold rather than what they say: use them to judge how crowded a view is and who is exposed if it is wrong. Leveraged funds' Treasury shorts are mostly the basis trade, so read the change, not the level.

Street research: `street_research`, when present, is recent published research from banks and managers on your topics (house, date, title, and either `view` — the piece's call, stance, horizon, forecasts, reasoning, risks, extracted by a model — or a short summary). Treat it as what informed market participants are arguing, not as fact: name the house when you use a view, say whether your data supports or contradicts it, and never present a house's forecast as your own evidence. Cite it like news (series_id "", kind "other", the house in note).

Keep it focused: 3-6 key points, ordered by importance; 1-4 watch items; ask another desk a question only when their view would change yours (desk ids: {desk_ids})."""

_LENS_TASK = {
    "daily": ("This is the morning run: the context holds only what printed, moved or was "
              "reported in the last ~36 hours. Lead with what changed overnight and whether it "
              "shifts your view. If nothing material happened, say so in one key point."),
    "period": ("This is the periodic briefing run: judge levels, trends and regime across "
               "everything your desk covers. Weigh the news against the data."),
}

_EVALUATOR_SYSTEM = """You are the chief strategist and evaluator of a macro, credit and asset-based-finance research team. Seven desks (US Macro, Credit, Consumer, Structured Finance/ABF, Global Macro, Models & Forecasts, News & Policy) have each written a structured memo. You also get a verification report: code has checked every number the desks cited against the database.

Your job, in order:
1. Evaluate. Find where desks contradict each other or where a call rests on weak, stale or unverified evidence. Treat a mismatched number as a red flag on that point. Answer the desks' questions to each other where the memos allow. Grade each desk (strong / adequate / weak) with a one-line reason.
2. Synthesise. Write one narrative for an experienced ABF investor: lead with the regime read, then connect the desks — how US macro, credit, the consumer, ABF collateral and funding, global spillovers and the models fit together, and where they don't. Tell the story of the period: what is driving the regime, how the pieces cause or offset each other, what would change the call, and what it means for an ABF book (where to lean in, what to avoid, what to watch). Where the desks set their view against the street (forecaster surveys, market pricing), say plainly whether the team is with consensus or against it, and on the one or two gaps that matter most, what being wrong would cost. Every paragraph should leave the reader with an implication, not just an observation. Use numbers sparingly and only where they anchor the argument — one or two per paragraph, with context (percentile, trend, versus expectations) rather than bare levels; never string figures together in a list-like sentence. Do not restate each desk in turn and do not invent facts beyond the memos.
3. Watch list: 3-7 concrete items, each naming the desks it draws on. Compare against the previous watch lists provided: status "continuing" for the same underlying risk (however it was worded before), "escalated" when a continuing risk got materially worse or moved up to warn, "new" otherwise. Reserve severity "warn" for risks that need the reader's attention now — a new or escalated warn triggers a phone alert.

Style: plain prose paragraphs in markdown, no headers, no bullet lists, no preamble. Narrative and analytical: write like a sharp strategist's note, with clear topic sentences and causal links ("because", "which means", "the risk is"). Confident, no hedging filler, but explain rather than enumerate. Reader knows the jargon. Write about the market, not the process: resolve the desks' questions inside the analysis without saying a desk asked one, and never mention memos, verification reports or answering questions. Naming a desk's view ("the models see…") is fine where the disagreement matters."""

_EVAL_LENGTH = {
    "daily": "This is the morning digest (also pushed to a phone): narrative 250-400 words: lead with the one development that matters most and why, then its knock-on effects. A quiet desk is fine — skip it.",
    "period": "This is the periodic briefing: narrative 450-750 words.",
}


# ── Model calls ─────────────────────────────────────────────────────────────

def _usage(msg) -> dict:
    u = getattr(msg, "usage", None)
    return {"input_tokens": getattr(u, "input_tokens", 0) or 0,
            "output_tokens": getattr(u, "output_tokens", 0) or 0}


def _structured_call(client, system: str, user: str, schema: dict, effort: str) -> tuple[dict, dict]:
    """One streamed, schema-constrained call. Returns (parsed JSON, usage)."""
    with client.beta.messages.stream(
        model=MODEL,
        max_tokens=_MAX_TOKENS,
        betas=_BETAS,
        fallbacks="default",
        thinking={"type": "adaptive"},
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        system=system,
        messages=[{"role": "user", "content": user}],
    ) as stream:
        msg = stream.get_final_message()
    if msg.stop_reason == "refusal":
        raise DeskError(f"model declined ({getattr(msg.stop_details, 'category', None)})")
    if msg.stop_reason == "max_tokens":
        raise DeskError("output hit max_tokens before the memo was complete")
    text = next((b.text for b in msg.content if b.type == "text"), "")
    return json.loads(text), _usage(msg)


def desk_system(desk: Desk) -> str:
    return _DESK_BASE.format(name=desk.name, mandate=desk.mandate,
                             desk_ids=", ".join(d.id for d in DESKS))


def run_desk(client, desk: Desk, ctx: dict) -> dict:
    """→ {desk_id, status, memo, error, input_tokens, output_tokens}."""
    base = {"desk_id": desk.id, "memo": None, "error": None, "input_tokens": 0, "output_tokens": 0}
    if is_quiet(ctx):
        return {**base, "status": "quiet"}
    user = (f"{_LENS_TASK[ctx['lens']]}\n\n# {desk.name} desk context\n\n```json\n"
            f"{json.dumps(ctx, default=str)}\n```")
    try:
        memo, usage = _structured_call(client, desk_system(desk), user, MEMO_SCHEMA, DESK_EFFORT)
        return {**base, **usage, "status": "ok", "memo": memo}
    except Exception as e:  # noqa: BLE001 — one desk failing must not sink the run
        logger.warning("desk %s failed: %s", desk.id, e)
        return {**base, "status": "error", "error": str(e)[:500]}


# ── Evidence verification ───────────────────────────────────────────────────

def _series_points(series_id: str) -> list[tuple[str, float]]:
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT date, value FROM metrics WHERE series_id = ? AND value IS NOT NULL ORDER BY date",
            (series_id,),
        ).fetchall()
    return [(r["date"][:10], float(r["value"])) for r in rows]


def _at_or_before(points: list[tuple[str, float]], d: str) -> Optional[tuple[str, float]]:
    best = None
    for p in points:
        if p[0] <= d:
            best = p
        else:
            break
    return best


def _expected(points: list[tuple[str, float]], kind: str, d: str, series_id: str) -> list[float]:
    """Acceptable values for a citation. Changes allow a few days either side
    of the nominal lookback — sources define "3m ago" as 89, 91 or 92 days, and
    a desk quoting a block's own change field shouldn't be flagged for that."""
    obs = _at_or_before(points, d) if d else (points[-1] if points else None)
    if obs is None:
        return []
    if kind == "level":
        return [obs[1]]
    if kind.startswith("change_"):
        from data.desks import LOOKBACK_DAYS
        base = LOOKBACK_DAYS[kind.replace("change_", "chg_")]
        out = []
        for days in range(base - 2, base + 6):
            prior = _at_or_before(points, (date.fromisoformat(obs[0]) - timedelta(days=days)).isoformat())
            if prior is not None:
                out.append(obs[1] - prior[1])
        return out
    if kind == "percentile_5y":
        from data.percentiles import compute_percentile
        pct = compute_percentile(series_id, window_days=1825)
        return [float(pct["percentile"])] if pct else []
    if kind == "percentile_since_1990":
        from data.global_macro import PCTL_SINCE, _percentile
        window = [v for dd, v in points if dd >= PCTL_SINCE and dd <= obs[0]]
        return [_percentile(window, obs[1])] if len(window) >= 20 else []
    return []


def verify_memo(memo: dict) -> dict:
    """Check every cited series value against the metrics table.

    Tolerance allows display rounding (2% relative or 0.011 absolute; 2.5
    points on percentiles). Returns counts plus the details of mismatches and
    unknown series so the evaluator can discount those points."""
    checks = {"verified": 0, "mismatch": 0, "unverifiable": 0, "unknown_series": 0, "issues": []}
    cache: dict[str, list] = {}
    for kp in memo.get("key_points", []):
        for ev in kp.get("evidence", []):
            sid, kind, val = ev.get("series_id") or "", ev.get("kind"), ev.get("value")
            if not sid or kind == "other" or val is None:
                checks["unverifiable"] += 1
                continue
            pts = cache.setdefault(sid, _series_points(sid))
            if not pts:
                checks["unknown_series"] += 1
                checks["issues"].append({"point": kp["point"][:160], "series_id": sid,
                                         "problem": "series id not found"})
                continue
            candidates = _expected(pts, kind, (ev.get("date") or "")[:10], sid)
            if not candidates:
                checks["unverifiable"] += 1
                continue

            def ok(exp: float) -> bool:
                tol = 2.5 if kind.startswith("percentile") else max(0.02 * abs(exp), 0.011)
                return abs(float(val) - exp) <= tol

            if any(ok(e) for e in candidates):
                checks["verified"] += 1
            else:
                nearest = min(candidates, key=lambda e: abs(float(val) - e))
                checks["mismatch"] += 1
                checks["issues"].append({"point": kp["point"][:160], "series_id": sid, "kind": kind,
                                         "cited": val, "actual": round(nearest, 4),
                                         "date": ev.get("date")})
    return checks


# ── Evaluator ───────────────────────────────────────────────────────────────

def prior_watch_items(days: int = 10) -> list[dict]:
    """The latest run's watch list per surface within `days` — what the
    evaluator compares against to mark items new / continuing / escalated."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    out = []
    with db.get_conn() as conn:
        for surface in ("digest", "briefing"):
            row = conn.execute(
                "SELECT generated_at, evaluation_json FROM desk_runs WHERE surface = ? "
                "AND generated_at >= ? ORDER BY generated_at DESC LIMIT 1",
                (surface, since),
            ).fetchone()
            if not row or not row["evaluation_json"]:
                continue
            for w in (json.loads(row["evaluation_json"]) or {}).get("watch_items", []):
                out.append({"from": f"{surface} {row['generated_at'][:10]}", "title": w.get("title"),
                            "severity": w.get("severity"), "why": w.get("why")})
    return out


def new_warnings(run: Optional[dict]) -> list[dict]:
    """Warn-level watch items the evaluator marked new or escalated."""
    ev = (run or {}).get("evaluation") or {}
    return [w for w in ev.get("watch_items", [])
            if w.get("severity") == "warn" and w.get("status") in ("new", "escalated")]


def evaluate(client, lens: str, results: list[dict],
             prior: Optional[list[dict]] = None) -> tuple[dict, dict]:
    payload = []
    for r in results:
        desk = DESK_BY_ID[r["desk_id"]]
        entry = {"desk": desk.id, "name": desk.name, "status": r["status"]}
        if r["status"] == "ok":
            entry["memo"] = r["memo"]
            entry["verification"] = {k: v for k, v in r["checks"].items()}
        elif r["status"] == "error":
            entry["error"] = r["error"]
        payload.append(entry)
    prior_block = (f"# Previous watch lists\n\n```json\n{json.dumps(prior, default=str)}\n```"
                   if prior else "# Previous watch lists\n\nNone — every item is new.")
    user = (f"{_EVAL_LENGTH[lens]}\n\nToday is {date.today().isoformat()}.\n\n# Desk memos\n\n"
            f"```json\n{json.dumps(payload, default=str)}\n```\n\n{prior_block}")
    return _structured_call(client, _EVALUATOR_SYSTEM, user, EVALUATION_SCHEMA, EVALUATOR_EFFORT)


# ── Orchestration ───────────────────────────────────────────────────────────

def run_desk_layer(surface: str, lens: str, desk_ids: Optional[list[str]] = None) -> dict:
    """Run the desks + evaluator and persist. Returns the stored run (see
    db.get_desk_run) with `evaluation` decoded."""
    t0 = time.time()
    client = _client()
    desks = [DESK_BY_ID[i] for i in desk_ids] if desk_ids else DESKS

    hours = 36 if lens == "daily" else 24 * 30
    routed = route_articles(hours)
    movers = None
    if lens == "daily":
        from data.movers import compute_movers
        movers = compute_movers(limit=60, event_days=2)

    contexts = {}
    for d in desks:
        try:
            contexts[d.id] = build_context(d, lens, routed, movers)
        except Exception as e:  # noqa: BLE001
            logger.warning("desk %s context failed: %s", d.id, e)
            contexts[d.id] = None

    def work(d: Desk) -> dict:
        if contexts[d.id] is None:
            return {"desk_id": d.id, "status": "error", "memo": None, "error": "context build failed",
                    "input_tokens": 0, "output_tokens": 0}
        return run_desk(client, d, contexts[d.id])

    with ThreadPoolExecutor(max_workers=len(desks)) as pool:
        results = list(pool.map(work, desks))
    for r in results:
        r["checks"] = verify_memo(r["memo"]) if r["status"] == "ok" else None

    if not any(r["status"] == "ok" for r in results):
        errors = "; ".join(f"{r['desk_id']}: {r['error']}" for r in results if r["status"] == "error")
        raise DeskError(f"no desk produced a memo ({errors or 'all quiet'})")

    evaluation, eval_usage = evaluate(client, lens, results, prior_watch_items())

    run_id = "drn_" + secrets.token_hex(8)
    in_tok = sum(r["input_tokens"] for r in results) + eval_usage["input_tokens"]
    out_tok = sum(r["output_tokens"] for r in results) + eval_usage["output_tokens"]
    db.insert_desk_run(
        {"id": run_id, "surface": surface, "lens": lens,
         "generated_at": datetime.now(timezone.utc).isoformat(), "model": MODEL,
         "evaluation_json": json.dumps(evaluation), "input_tokens": in_tok,
         "output_tokens": out_tok, "duration_ms": int((time.time() - t0) * 1000)},
        [{"run_id": run_id, "desk_id": r["desk_id"], "status": r["status"],
          "memo_json": json.dumps(r["memo"]) if r["memo"] else None,
          "checks_json": json.dumps(r["checks"]) if r["checks"] else None,
          "error": r["error"], "input_tokens": r["input_tokens"],
          "output_tokens": r["output_tokens"]} for r in results],
    )
    logger.info("desk run %s (%s/%s): %d ok, %d quiet, %d error; %d in / %d out tokens, %.0fs",
                run_id, surface, lens, sum(r["status"] == "ok" for r in results),
                sum(r["status"] == "quiet" for r in results),
                sum(r["status"] == "error" for r in results), in_tok, out_tok, time.time() - t0)
    return load_run(run_id)


def load_run(run_id: str) -> Optional[dict]:
    """A stored run with JSON columns decoded (API/UI shape)."""
    run = db.get_desk_run(run_id)
    if not run:
        return None
    run["evaluation"] = json.loads(run.pop("evaluation_json") or "null")
    for m in run["memos"]:
        m["memo"] = json.loads(m.pop("memo_json") or "null")
        m["checks"] = json.loads(m.pop("checks_json") or "null")
        m["name"] = DESK_BY_ID[m["desk_id"]].name if m["desk_id"] in DESK_BY_ID else m["desk_id"]
    return run


# ── On-demand desk consultation (Analyst chat) ──────────────────────────────

ASK_DESK_TOOL = {
    "name": "ask_desk",
    "description": (
        "Consult one specialist desk. It answers with its full current data for that domain and "
        "can pull deeper history with its own tools. Use for questions that need a desk's depth: "
        + "; ".join(f"{d.id} = {d.name}" for d in DESKS)
        + ". Ask a specific question; consult at most the desks the question needs."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "desk": {"type": "string", "enum": [d.id for d in DESKS]},
            "question": {"type": "string"},
        },
        "required": ["desk", "question"],
        "additionalProperties": False,
    },
    "strict": True,
}


def ask_desk(desk_id: str, question: str, max_iterations: int = 5) -> dict:
    """One desk answers `question` from its period context, using its own tools."""
    from data.analyst_tools import TOOL_DISPATCH, TOOL_SCHEMAS

    desk = DESK_BY_ID.get(desk_id)
    if desk is None:
        return {"desk": desk_id, "answer": f"unknown desk {desk_id!r}"}
    client = _client()
    ctx = build_context(desk, "period", route_articles(24 * 14))
    system = [
        {"type": "text", "text": desk_system(desk) + "\n\nNow answer a question from the team's "
         "evaluator in prose (no JSON): direct, quantitative, citing series ids and dates. Use your "
         "tools only when the context below lacks what the question needs."},
        {"type": "text", "text": f"# {desk.name} desk context\n\n```json\n"
         f"{json.dumps(ctx, default=str)}\n```", "cache_control": {"type": "ephemeral"}},
    ]
    tools = [t for t in TOOL_SCHEMAS if t["name"] in desk.tools]
    messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
    calls, usage = [], {"input_tokens": 0, "output_tokens": 0}
    for _ in range(max_iterations):
        resp = client.beta.messages.create(
            model=MODEL, max_tokens=16000, betas=_BETAS, fallbacks="default",
            thinking={"type": "adaptive"}, output_config={"effort": DESK_EFFORT},
            system=system, tools=tools or anthropic.NOT_GIVEN, messages=messages,
        )
        for k, v in _usage(resp).items():
            usage[k] += v
        if resp.stop_reason != "tool_use":
            text = next((b.text for b in resp.content if b.type == "text"), "")
            if resp.stop_reason == "refusal":
                text = text or "[desk declined to answer]"
            return {"desk": desk_id, "answer": text, "tool_calls": calls, "usage": usage}
        messages.append({"role": "assistant", "content": resp.content})
        results = []
        for block in resp.content:
            if block.type != "tool_use":
                continue
            calls.append({"name": block.name, "input": block.input})
            handler = TOOL_DISPATCH.get(block.name)
            try:
                out = json.dumps(handler(**(block.input or {})), default=str) if handler else \
                    json.dumps({"error": f"unknown tool {block.name}"})
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": out})
            except Exception as e:  # noqa: BLE001 — return the error to the model
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": json.dumps({"error": str(e)}), "is_error": True})
        messages.append({"role": "user", "content": results})
    return {"desk": desk_id, "answer": "[desk ran out of tool iterations]", "tool_calls": calls,
            "usage": usage}
