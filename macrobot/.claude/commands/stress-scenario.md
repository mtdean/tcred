---
description: Define and run a stress/shock scenario through all compatible models
---

Run a stress scenario named/described in `$ARGUMENTS`.

Steps:
1. Express the scenario as `ShockPath`s over exogenous drivers (e.g. +200bp rate shock,
   HY spread blowout to a target OAS, growth stop). Reuse the standard scenario library
   in `scenarios/` where one matches.
2. For each compatible model: clone its `ModelConfig` (never mutate the baseline), apply
   the shock, call `simulate()`, and write results to the store tagged with the scenario
   name + run_ts.
3. Summarize the scenario's implied paths for credit/rates/employment variables and
   contrast with the current baseline forecast.
4. Export via `reporting/tcred.py` under the scenario tag.

Keep scenario definitions reusable and parameterized — add genuinely new ones to the
standard library.
