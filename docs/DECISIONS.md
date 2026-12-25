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
| 2026-12-25 | Added `src/ingest.py` for the ingest stage | `db.py` should only connect and run SQL | Putting stage logic in `db.py` | M1 |
| 2026-12-25 | Synthetic loans now write numbers as `3600.0`, without percent signs | The real file does. The loader still accepts percent signs | Leaving the formats `DATA_SPEC.md` expected | M1 |
| 2026-12-25 | Odd values are kept and reported: incomes above 1 million, and utilisation above 100% | Utilisation above 100% is possible when a borrower is over the limit. WoE bins limit the effect of extremes | Deleting or capping them | M1, M3 |
| 2026-12-25 | LGD formula stays as specified | Payments add up only when recoveries are counted separately, so principal doesn't include them | Changing the formula | M6 |
| 2026-12-25 | M2 leaves out loans issued from July 2014 | Default rates by quarter and grade in that period are M5 results, and the period is locked | Curves for all 15 quarters now. They can be added in M5 | M2, M5, M8 |
| 2026-12-25 | The default timing curve uses train only | `MODEL_SPEC.md` uses it to spread expected loss, so it can't learn from later loans | Using every loan in M2 | M6 |
| 2026-12-25 | Vintage curves run past month 36 | Some borrowers pay late, then default after the term. Stopping at 36 would leave the curves short of the final default rate | Moving late defaults into month 36, which M6 does for ECL only | M2, M6 |
| 2026-12-25 | Kept the default month estimate as specified | On loans before the locked period, the last payment date agrees closely with the number of instalments paid, so it rarely reflects a recovery. Loans with no payment date had paid no instalments | Adjusting the dates | M2, M6 |
| 2026-12-25 | Train starts in September 2012, not January | Several credit bureau fields are almost empty before then, so "missing" would mean "issued early". | Keeping January and letting missing bins absorb it | M3 onwards |
| 2026-12-25 | Among 8 to 12 features, use the fewest within 0.001 of the best tune AUC | A simpler scorecard is easier to defend | Always taking the highest AUC | M4 |
| 2026-12-25 | One average LGD for every loan | Segments cut the tune error by about 0.1%, below the 1% needed | LGD by loan size and purpose | M6 |
| 2026-12-25 | Provisional cut-off of 22% PD, chosen on tune before OOT was opened | Returns on tune fall from about 23%. No file proves it was chosen first. It was written to the config after the validate stage first ran, because an edit failed, but its value didn't change | Leaving it empty, which stops the pipeline | M7. The owner should confirm |
| 2026-12-25 | The shuffled-target test runs 40 times | One shuffle gave 0.624, which looked like leakage. The average is 0.506 | A single shuffle | M5 |
| 2026-12-25 | Validate was rerun after OOT was opened, with the same model | Only the shuffle test, reports and cut-off columns changed. `oot_opened.json` and `model_card.json` hold the same fingerprint | Changing the model | M5 to M7 |
| 2026-12-25 | Grade benchmark isn't recalibrated on tune | `MODEL_SPEC.md` defines it as train default rates. Its AUC is unaffected, but its Brier score is slightly worse as a result | Calibrating it too | M5 |
| 2026-12-25 | Sub-grade added as a benchmark after OOT was opened, for reporting only | An independent review found that grade alone understates the lender's rating. Sub-grade beats the scorecard by 0.009 AUC | Reporting the tie with grade only | M5. The champion is unchanged |
| 2026-12-25 | The cut-off is also compared with declining by the lender's ratings | Beating random declines doesn't show an advantage over what the lender already had | Random declines only | M7 |
| 2026-12-25 | Train was rerun once after OOT was opened | The first full run stopped at the cut-off. The scorecard's fingerprint is identical, but XGBoost, LGD and the cut-off aren't covered by it | Not disclosing it | M4 to M7 |
| 2026-12-25 | The `Loans` measure is named `Number of loans` in Power BI | Power BI ignores capital letters, so it clashed with the `loans` column | Renaming the exported column | M8 |
| 2026-12-25 | The dashboard is a Power BI project (`.pbip`), built from text files | Git can track the changes | Building it by hand | M8 |
| 2026-12-25 | Dashboard has page buttons, dropdown filters and a funding cost what-if | The cut-off only pays when costs are higher than what the declined loans earn, so the reader needs to test that | A cut-off picker alone | M8 |
