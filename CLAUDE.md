# Credit Risk Scorecard and ECL Engine

Portfolio project for credit risk, risk analytics and model validation internships. It predicts loan default (PD), estimates loss (LGD, EAD, ECL-style), recommends an approval cut-off, and challenges its own model in a validation note.

The owner must be able to defend every number and design choice in an interview. Prefer simple, explainable code over clever code.

## Read before working

- `docs/IMPLEMENTATION_PLAN.md`: milestones and acceptance checks. Work on one milestone at a time.
- `docs/ARCHITECTURE.md`: folders, data flow, module contracts.
- `docs/DATA_SPEC.md`: population, target, allowed features, leakage list. Read for M1 to M3.
- `docs/MODEL_SPEC.md`: formulas and methods. Read for M4 to M7.
- `docs/POWERBI_SPEC.md`: read for M8 only.
- `PROGRESS.md`: current state. Update it at the end of every milestone.
- `docs/DECISIONS.md`: log any departure from the specs, with the reason.

## Commands

Activate the virtual environment before starting Claude Code.

```
python -m pytest -q
python -m ruff check .
python -m src.run --stage ingest|vintage|features|train|validate|ecl|cutoff|export
python -m src.run --stage all
python -m src.run --stage all --sample
```

`--sample` uses the synthetic fixture, never real data, and writes only under `sample/`. Never quote a number from `sample/` as a result. Build the runner in M0, and add each stage in its milestone.

## Rules that must not be broken

1. **No leakage.** Only columns on the allow-list in `docs/DATA_SPEC.md` may enter a PD model. Never select features by dropping known-bad columns.
2. **Out-of-time data is locked.** Do not use the OOT set to choose bins, features, parameters, calibration or cut-off. Open it in M5, after the model is frozen.
3. **Never invent a result.** Every number in a document must come from a file in `reports/`. Write `TBD` until it exists.
4. **No SMOTE, resampling or class weights in the champion model.** They distort predicted probabilities, which ECL depends on.
5. **Fit on train only.** Bins, imputation, scaling and LGD segments are learned from the train split.
6. **Do not chase a metric.** AUC above 0.80 on this data is a leakage alarm: stop and investigate.
7. **Call it "ECL-style".** It is US consumer data and is not RBI or IFRS 9 compliant.
8. **Never commit raw or loan-level data**, and never print more than 20 loan rows.

## Working style

- Do not load the raw CSV into pandas. Use DuckDB, and pull only the needed columns.
- SQL goes in `sql/*.sql`, not in Python strings. It is a portfolio exhibit, so comment the intent.
- Parameters live in `config/project.yaml`. No magic numbers in code.
- Write or update tests with each change. Run tests and ruff before saying something is done.
- If real data contradicts a spec, stop, show the evidence and ask. Do not quietly work around it.
- Do not add a web app, API, Docker, MLflow, deep learning or new dependencies without asking.
- Commit at the end of a milestone when asked. Never push without asking.

## After each milestone, tell the owner

1. What was built, and the evidence that it works.
2. The two or three results that matter, in plain English.
3. Three interview questions this milestone invites, with short answers based on the actual results.
4. Anything uncertain or weaker than expected.
