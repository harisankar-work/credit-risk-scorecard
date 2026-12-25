# Credit risk scorecard and ECL-style loss engine

**Which personal loans will default, how much will be lost, and where should a lender draw the line?** This project answers those questions on 477,610 US LendingClub loans, and then challenges its own model.

**Built with:** SQL (DuckDB), Python (pandas, scikit-learn, XGBoost), Power BI, pytest

## Result

Tested on 284,972 later loans that played no part in building the model:

| Question | Answer |
|---|---|
| Does the scorecard rank risk? | Yes, moderately. AUC 0.663, Gini 0.327 |
| Does it beat the lender's own rating? | **No.** It ties with the 7-level grade on AUC (0.664) and trails the finer sub-grade (0.673) |
| What does explainability cost? | XGBoost reaches AUC 0.679, a gap of 0.016 |
| Are the PDs right? | Slightly low: 13.5% predicted, 14.7% actual |
| Is the loss forecast right? | It predicted 87% of the loss that happened |
| What would a 22% PD cut-off do? | Approve 89% of loans and cut loss by 20%. Declining the same number at random cuts it by 11% |

The scorecard uses ten application and credit bureau fields and never sees the lender's rating. It comes close, but it isn't a reason to replace that rating. Grade is also ahead on KS, at 0.257 against 0.235.

![Predicted and actual default on later loans](reports/figures/calibration.png)

Actual default was above the prediction in nine of the ten risk groups. Default rates rose after the model was built, so it would need recalibrating before use.

## Dashboard

**Where is the risk?** The two riskiest score bands hold 59% of expected loss but 39% of lending.

![Portfolio page](reports/figures/dashboard_1_portfolio.png)

**Can we trust the model?** It ranks risk about as well as the lender's grade, but its predictions ran about 1 point low.

![Model page](reports/figures/dashboard_2_model.png)

**Where should we draw the line?** It depends on costs. At a 22% cut-off, declining the riskiest loans loses $6.7M if funding and running costs are 1% of the amount lent, roughly breaks even at 3%, and gains $7.2M at 5%. The what-if box lets you test your own figure.

![Decision page](reports/figures/dashboard_3_decision.png)

## Method

1. **Data:** SQL in DuckDB turns 2.26 million rows into 500,819 finished 36-month loans. Every removed row is counted.
2. **Time split:** train September 2012 to December 2013, tune January to June 2014, test July 2014 to September 2015.
3. **Scorecard:** weight of evidence bins, logistic regression and points. Ten features, all known at application.
4. **Rivals:** the lender's grade, its finer sub-grade, and XGBoost on the same raw fields.
5. **Loss:** PD x LGD x exposure by month, for a base case and two illustrative stresses.
6. **Cut-off:** chosen on tune, then tested once on later loans against random declines.

Leakage is controlled with an allow-list of features, separate tables for outcomes, and code that refuses to load the test loans until a model is frozen.

## Limits

- US borrowers of one online lender, 2012 to 2015. Not for Indian borrowers or live decisions.
- **ECL-style only.** It is not RBI or IFRS 9 compliant.
- Approved loans only, so it says nothing about rejected applicants.
- Default month is estimated from the last payment date.
- PDs are far too low for small business loans: 12.5% predicted, 23.1% actual. The same gap was already there in the training loans.
- All ten risk groups made money before funding costs, so whether to decline loans depends on costs this data doesn't have.
- Declining by the lender's sub-grade avoids more loss than this scorecard (24% against 20%), but gives up more return (7% against 4%).

## Run it

```
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
python -m src.run --stage all --sample
python -m pytest -q
```

`--sample` uses synthetic loans, so it needs no download. For the real results, put Kaggle's `accepted_2007_to_2018Q4.csv.gz` in `data/raw/` and leave out `--sample`.

## What is where

| Folder | Contents |
|---|---|
| `sql/` | Loading, population, model tables and vintage curves |
| `src/` | One module per stage: features, scorecard, validation, loss, cut-off, export |
| `config/` | Every setting, in one file |
| `tests/` | 183 tests, including checks against hand calculations |
| `reports/` | Result tables, charts and the dashboard's data |
| `powerbi/` | The dashboard, as a `.pbix` file and as a text-based project |
| `docs/` | Method, validation note, cut-off memo and decision log |

## Read more

- [Validation note](docs/VALIDATION_NOTE.md): results, challenge tests and findings
- Dashboard: open [credit_risk.pbix](powerbi/credit_risk.pbix) in Power BI Desktop. To refresh it, point the `DataFolder` parameter at your copy of `reports/powerbi/`
- [Cut-off memo](docs/CUTOFF_MEMO.md): recommendation and trade-off
- [Decision log](docs/DECISIONS.md): what changed from the plan, and why
- [Result tables](reports/tables/)

<!-- Sources in reports/tables/: split_summary, model_metrics, calibration_summary, calibration_deciles, loss_backtest, cutoff_oot, segments, purpose_development, cutoff_lender, risk_group_returns, ecl_by_band. The cost what-if uses reports/powerbi/fact_cutoff.csv, population_waterfall. 477,610 = train + tune + oot in split_summary. -->
