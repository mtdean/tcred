# Architecture — the HTTP service

`src/macrobot/service/` is the boundary TCRED (and any other consumer) reads
from. It's a small FastAPI app that:

1. **Discovers** available scenarios (YAML + library + Fed CCAR cycles).
2. **Runs** scenarios on demand through a lazy SW/ACM/EBP engine.
3. **Surfaces** the forecast store as tidy JSON.
4. **Reserves** URL space for the future YAML editor (501 stubs).

It binds to `127.0.0.1:8001` by default — a *local* hand-off, not a public API.

## Process model

```
python -m macrobot.service
    ↓
create_app(catalog=Catalog(), engine=RealEngine(), store=ForecastStore())
    ↓
uvicorn on 127.0.0.1:8001
```

`create_app(...)` is parameterized so tests can pass a `FakeEngine` and a tmp
catalog/store without touching FRED or disk. Production calls it with no args.

## Modules

| File              | Role                                                              |
|-------------------|-------------------------------------------------------------------|
| `app.py`          | `create_app(...)`, route definitions, CORS, dep injection         |
| `discovery.py`    | `Catalog` — scans yaml + registers library + Fed scenarios        |
| `engine.py`       | `Engine` protocol + `RealEngine` (lazy SW/ACM/EBP fit, refit knob)|
| `schemas.py`      | Pydantic wire schemas (versioned: `MACROBOT_API_VERSION`)          |
| `__main__.py`     | `python -m macrobot.service` entry (uvicorn)                       |

See [`docs/api/SERVICE.md`](../api/SERVICE.md) for the route table + JSON
schemas. This doc focuses on the *internals*.

## Dependency injection

FastAPI closures capture three dependencies per app:

```python
def get_catalog() -> Catalog:  return catalog_
def get_engine() -> Engine:    return engine_
def get_store() -> ForecastStore: return store_
```

Routes take them via `Depends(get_catalog)`. Tests override:

```python
app.dependency_overrides[get_engine] = lambda: FakeEngine()
```

The closure-default pattern (vs `Annotated[X, Depends(get_x)]`) is deliberate:
because the providers are defined inside `create_app(...)`, the closure scope
isn't visible to `typing.get_type_hints()` when `from __future__ import
annotations` is active. The default-value form works; the Annotated form
returns 422. Each `Depends(...)` line carries `# noqa: B008` to silence the
linter false-positive.

## The lazy engine

ACM and EBP each take a few seconds to fit from FRED. The service holds a
singleton `RealEngine` that:

- Fits SW, ACM, EBP **on first** `get_models()` call.
- Caches the fitted triple on the engine instance.
- Re-fits when `get_models(refit=True)` is called (admin endpoint).

First `POST /scenarios/{name}/run` is ~60s. Subsequent calls are seconds. The
TCRED proxy must use a timeout ≥120s for the first call.

## The catalog (scenario discovery)

`Catalog(scenarios_dir=...)` scans three sources lazily:

- **YAML**: `*.yaml` under `MACROBOT_SCENARIOS_DIR` (default
  `scenarios/examples/`).
- **Library**: built-in Python constructors (e.g.
  `ccar_severely_adverse_2026_analog`).
- **Fed**: `load_fed_ccar(level, year=...)` for the current cycle. Loaders are
  zero-arg callables; we don't fetch the Fed CSV until the user selects that
  scenario.

`catalog.refresh()` re-scans the YAML directory. `?refresh=true` on
`/scenarios` triggers it — useful when the YAML editor lands.

## CORS

```python
allow_origins = MACROBOT_ALLOWED_ORIGINS or [
    "http://localhost:5173", "http://127.0.0.1:5173",   # Vite dev
    "http://localhost:8000", "http://127.0.0.1:8000",   # TCRED FastAPI
]
```

In production TCRED proxies via its own backend, so the browser actually talks
to TCRED, not macrobot — CORS is only relevant if the frontend calls macrobot
directly (don't, for the current architecture).

## URL schema (reserved + live)

| Route                              | Status   | Purpose                                |
|------------------------------------|----------|----------------------------------------|
| `GET  /healthz`                    | 200      | Liveness check                          |
| `GET  /version`                    | 200      | Macrobot / API / TCRED schema versions  |
| `GET  /scenarios`                  | 200      | Catalog listing                          |
| `GET  /scenarios/{name}`           | 200/404  | Assumptions JSON                         |
| `POST /scenarios/{name}/run`       | 200      | Sync run; appends to store               |
| `GET  /forecasts`                  | 200      | Store query (model/scenario filters)     |
| `GET  /export/tcred`               | 200      | Schema-versioned latest-cut tidy export  |
| `POST /admin/refit`                | 200      | Force re-fit of SW/ACM/EBP               |
| `POST /admin/export-tcred-file`    | 200      | Write tidy artifact to disk              |
| `POST /scenarios`                  | 501      | Reserved for editor (create)             |
| `PUT  /scenarios/{name}`           | 501      | Reserved for editor (update)             |
| `DELETE /scenarios/{name}`         | 501      | Reserved for editor (delete)             |

The 501 stubs are behind the `MACROBOT_EDITOR` env flag — when Phase B lands
the editor, we flip the flag and wire the handlers.

## Error mapping

- 404 — scenario name unknown.
- 422 — Pydantic validation (bad query params).
- 500 — engine failure during a run (typically missing `FRED_API_KEY` on first
  fit, or FRED returning an unusable series).

Callers (TCRED) should map 5xx + timeouts to a user-friendly "macrobot
service unavailable" state, not surface the raw error.

## Where to read next

- **API doc**: [`../api/SERVICE.md`](../api/SERVICE.md) — full route specs.
- **TCRED handoff brief** (in the project history) — Phase B consumer-side wiring.
