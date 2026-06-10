---
description: Implement a model from a knowledge/papers note into the macrobot package with a reproduction test
---

Implement the model named in `$ARGUMENTS` (slug of a `knowledge/papers/` note).

Steps:
1. Read the paper note. Confirm it has a defined results-to-reproduce target + tolerance.
2. Implement under the correct family in `src/macrobot/models/`, subclassing
   `MacroModel`. Reuse `data/` loaders and `data/transforms.py` — do not re-implement
   shared concerns. Expose all assumptions via a frozen `ModelConfig` dataclass.
3. Implement `required_series`, `fit`, `forecast`, and `reproduce`. Register the model
   in `forecasts/registry.py`.
4. Write `tests/test_<slug>.py` that runs `reproduce()` against cached fixture data and
   asserts pass within tolerance. No network in tests.
5. Run `ruff`, `mypy`, `pytest`. Only mark the model non-experimental when the
   reproduction test passes.

Heavily factor: anything reusable by another model belongs in a base class or util.
