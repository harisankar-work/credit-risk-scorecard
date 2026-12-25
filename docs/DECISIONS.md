# Decision log

Add a row whenever work departs from a spec or a real choice is made. Newest at the bottom.

| Date | Decision | Why | Alternative rejected | Affects |
|---|---|---|---|---|
| 2026-12-25 | LendingClub data | Has issue dates, principal repaid and recoveries, so LGD and time-based testing are possible | Home Credit: richer tables, but I found no recovery amounts | All |
| 2026-12-25 | 36-month loans issued Jan 2012 to Sep 2015 | Loans have had time to finish | All loans with a final status: biased for recent years | M1 onwards |
| 2026-12-25 | Lender's grade and interest rate kept out of the champion | They already contain a risk decision | Including them: higher score, weaker story | M4 |
| 2026-12-25 | No resampling or class weights | PDs must match real default rates | SMOTE | M4, M6 |
| 2026-12-25 | `--sample` runs write only under `sample/` | Synthetic numbers could otherwise overwrite real reports or models | One shared output folder | All |
| 2026-12-25 | Demo cut-off of 0.15 in sample runs only | The sample run has to finish before the owner has chosen a real cut-off | A default cut-off for real runs | M7, M9 |
| 2026-12-25 | Added a `vintage` stage | M2 had no stage in the runner | Hiding it inside `ingest` | M2 |
| 2026-12-25 | LGD segment minimum of 30 defaults in sample runs only | 5,000 synthetic loans can't reach 500 defaults per segment | A much larger fixture | M6 |
| 2026-12-25 | Python 3.14 in place of 3.13 | 3.13 is not installed, and every pinned version is available for 3.14 | Installing 3.13 | All |
| 2026-12-25 | Raw file: `accepted_2007_to_2018Q4.csv.gz` from Kaggle `wordsforthewise/lending-club`, CC0 licence, 392,582,231 bytes, SHA-256 `55c16f75120f897683f02e7aabcf080d0e4a20c4832feb1d592cfa941bd62a2d` | Kept compressed, because DuckDB reads it directly. The header has 151 columns, and all 41 required ones are present | The unzipped CSV | M1 onwards |
| 2026-12-25 | Our own binning in `src/binning.py`, in place of `optbinning` | Windows Smart App Control blocks a file `optbinning` needs. Ours follows the same rules and is easier to explain | Installing WSL, or turning off Smart App Control | M3, M4 |
| 2026-12-25 | Flag features where a group of at least 5% of loans has only good or only bad outcomes | Merging hides such a group, so a leaking feature could show an IV of 0 and be dropped without investigation | Relying on the IV above 0.5 check alone | M3, M4 |
