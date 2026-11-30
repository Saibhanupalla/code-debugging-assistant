# Evaluation fixture

Eighteen independent Python cases:

- `F01`–`F15` repairable bugs
- `C01` already-correct control
- `C02` insufficient-evidence control
- `C03` unreproducible/ambiguous-contract control

Each case has visible symptom tests in `repo/` and sealed tests plus gold
metadata in `oracle/`. The clerk may index only `repo/`. Hidden tests are
injected after generation for scoring and never enter the runtime gate.

The development split is `F01`–`F10`, `C01`, and `C02`. The holdout split is
`F11`–`F15` and `C03`.

```bash
python -m eval.run
```

The current harness scores deterministic retrieval. Repair, citation, sandbox,
and refusal metrics stay `not_run` until a configured model and OrbStack engine
are available.
