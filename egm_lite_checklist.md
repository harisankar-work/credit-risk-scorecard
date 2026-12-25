# EGM-Lite checklist: credit-risk-scorecard, M0 skeleton

**Spec Review Status:** 9 findings, all accepted and included below. Not re-reviewed.

**Goal:** a runner, a validated config, a reproducible synthetic loan file and passing tests.
No SQL, model or risk calculation is built in M0.

**Project folder:** `C:\dev\credit-risk-scorecard` (does not exist yet).
**Source pack:** `credit-risk-scorecard.zip`, supplied by the owner.
**Review baseline:** the unmodified pack. Before the first edit, keep an untouched copy
in the session scratchpad to compare against. The project folder did not exist and has no
starting commit. No commit is made without the owner's agreement.

## Tasks

### Set up

- [x] Extract the pack to `C:\dev\credit-risk-scorecard`. Stop if the folder already exists.
- [x] Run `git init`, create `.venv` with Python 3.14 and install `requirements.txt`.
      Reason for 3.14: 3.13 is not installed and all pins resolve on 3.14. If a package fails to
      install or import, stop and ask. Do not change pins.
- [x] Create the missing folders: `sql/`, `src/`, `tests/`, `reports/tables/`,
      `reports/figures/`, `reports/powerbi/`, `powerbi/`. Use `.gitkeep` where empty.
      Folders under `data/`, `models/` and `sample/` are created at run time, because git ignores them.

### Real data (Kaggle)

- [x] Get the accepted-loans file from Kaggle's "All Lending Club loan data" and put it in
      `data/raw/`, unedited. If Kaggle asks for a sign-in or terms, the owner does that step.
  - Set `paths.raw_file` to the name of the file received (`.csv` or `.csv.gz`).
  - Record its source, licence, size and SHA-256 in `docs/DECISIONS.md`.
  - Do this before building the fixture. Compare the header with one explicit list of raw source
    columns (`RAW_COLUMNS`), using DuckDB. If any are missing, stop, record it and ask.
    Read the header only: loading and cleaning stay in M1.
  - Confirm git ignores the file.

### Binning (added after the owner chose it over `optbinning`)

- [x] `src/binning.py`, `tests/test_binning.py`: WoE bins that follow `MODEL_SPEC.md`, fitted on train only.
- [x] Add `scorecard.starting_groups` to the config. Remove `optbinning` from `requirements.txt`.
- [x] Update `MODEL_SPEC.md`, `ARCHITECTURE.md`, `DECISIONS.md` and `PROGRESS.md`.
- Not connected to a stage yet. That is M3 (IV table) and M4 (scorecard).

### Config

- [x] `config/project.yaml`: add a `sample` block that overrides only these settings:
  - every path, so all sample files sit under `sample/` (fix 1)
  - `cutoff.chosen_pd: 0.15`, labelled demo only, not a recommendation (fix 2)
  - `loss.min_defaults_per_lgd_segment`, set to 30 (fix 4)
- [x] `config/project.yaml`: add `fixture.base_loans: 5000` to the main config.
- [x] `src/config.py`: load the YAML and apply the `sample` block only when asked.
  - Fail with the full key name when a key is missing or unknown.
  - Check that splits are in date order, do not overlap and sit inside the population dates.
  - Check that scenario weights add up to 1.
  - Resolve paths from the project root with `pathlib`.
  - Return a hash of the effective config, as sorted JSON, so sample and real runs differ.

### Synthetic loans

- [x] `src/fixture.py`: write a CSV with the raw file's column names and text formats,
      using the config seed.
  - Include every column in `RAW_COLUMNS`: features, comparison, outcomes and filters.
  - All 5,000 base loans pass every filter, at least 100 in each month. Faulty loans are extra.
  - Each faulty loan has exactly one fault. At most one unresolved loan in any in-window month.
  - Policy-exception and unresolved loans are in-window. The unmatured vintage is after Sep 2015.
  - The latest payment date is February 2019 or later.
  - Formats: `Dec-2013`, ` 36 months`, percentages as text, blanks for missing values.
  - Default risk depends on the features, so later stages have a signal to find.
  - Payments add up: total = principal + interest + late fees + recoveries.
  - Deliberate faults: footer row, duplicate IDs, null last payment dates, an unmatured vintage,
    a policy-exception status.
  - Also include 60-month and joint loans, so each population filter removes something.
  - Return the expected rows removed at each of the six filters. Duplicates are N extra exact copies.

### Runner

- [x] `src/run.py`: accept `--stage` and `--sample`.
  - Stages in order: ingest, **vintage** (fix 3), features, train, validate, ecl, cutoff, export, all.
  - An unbuilt stage exits with a non-zero code and names the milestone that will build it.
  - `--sample` creates the fixture first. A real run checks for the raw file first, then for
    unbuilt stages. The entry function takes a project root, so tests can use a temporary folder.
  - Write `run_manifest.json` to the active reports folder: time, git commit, config hash,
    row counts, stage, status (`ok`, `not_built`, `failed`) and `data_source` (`synthetic` or
    `real`). Write it on an unbuilt exit too.
    Git commit is null when there is no commit yet.

### Tests

- [x] `tests/test_config.py`: valid config loads; missing, unknown, overlapping-split and
      bad-weight configs each fail; sample overrides apply only in sample mode;
      no sample path equals or sits inside a real path.
- [x] `tests/test_fixture.py`: same seed gives identical bytes; a different seed differs;
      required columns exist; every planted fault is present in the stated number;
      payment fields add up.
- [x] `tests/test_run.py`: an unbuilt stage exits non-zero with its milestone; an unknown stage
      is rejected; a missing raw file gives the clear message; a sample run leaves the real
      `data/`, `models/` and `reports/` unchanged; the manifest has every field.

### Project files

- [x] `.gitignore`: add `sample/`.
- [x] `pyproject.toml`: change the ruff target from `py313` to `py314` (fix 5).
- [x] `CLAUDE.md`, `START_HERE.md`, `docs/ARCHITECTURE.md`: add the `vintage` stage, the
      `sample/` folder and Python 3.14 where each applies.
- [x] `docs/DECISIONS.md`: log the five fixes with reasons.
- [x] `PROGRESS.md`: record M0 evidence only after the checks below pass.

### Code review fixes (7 findings, all accepted)

- [x] [1] `src/binning.py`: flag a feature when a group of at least 5% of loans has only one outcome.
- [x] [2] `docs/MODEL_SPEC.md`, `src/binning.py`: state the rule for categories not seen in train.
- [x] [3] `src/run.py`: write a `failed` manifest when the fixture build fails.
- [x] [4] `src/config.py`: reject sample paths that overlap real paths.
- [x] [5] `reports/run_manifest.json`: create it again with the current config.
- [x] [6] `tests/`: cover `--sample` parsing, git commit, one-sided groups, invalid and empty config.
- [x] [7] `docs/DATA_SPEC.md`: use the `.csv.gz` file name.

## Done when

- [x] `python -m pytest -q` passes.
- [x] `python -m ruff check .` passes.
- [x] The raw file is in `data/raw/`, its SHA-256 is logged and the header result is recorded.
- [x] Two fixture builds with the same seed have the same SHA-256.
- [x] `python -m src.run --stage all --sample` builds the fixture, then stops at `ingest` with the
      "built in M1" message. A full pass is an M9 check, not an M0 one.

## Deferred, with the milestone that must settle it

- `[⚠️ UNVERIFIED]` Real column names and text formats. The fixture follows `DATA_SPEC.md`,
  which was written before the file was opened. **M0:** compare the header.
  **M1:** compare value formats with the fixture, and correct the fixture if they differ.
- `[⚠️ UNVERIFIED]` Whether `total_rec_prncp` includes recoveries. This could change the LGD
  formula. **M1:** run the payment reconciliation in `DATA_SPEC.md`.
- `[⚠️ UNVERIFIED]` Snapshot date is at least five months after the last loan matures.
  **M1:** check the latest `last_pymnt_d`.
- **M4:** frozen model files must record `data_source`, and loading must refuse a mismatch.
- **M7:** real runs report the tune table and stop until the owner sets `chosen_pd`.
- **M9:** the validation note must say tune results are optimistic, because tune is used for
  feature choice, calibration, XGBoost tuning and the cut-off.

## Out of scope for M0

- Loading or cleaning the real data, which is M1.
- Any SQL, scorecard fitting, validation, ECL, cut-off or Power BI work.
- Commits, pushes and new dependencies.

---

### 🔍 Assumption Lifecycle Legend:

- `[⚠️ UNVERIFIED]`: Siloed external contract. Requires indisputable evidence to verify.
- `[⏳ ACK]`: Acknowledged assumption. Factual evidence unavailable; risk accepted and
  opaque-box empirical test strictly scheduled.
