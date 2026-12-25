# Start here

This file is for you. Claude Code reads `CLAUDE.md` by itself.

## Local or cloud?

**Use Claude Code locally on your laptop.**

| | Local | Cloud |
|---|---|---|
| 1.6 GB loan file | Download once, stays there | The data can't go in the repo, so you would have to supply it to the session separately |
| Power BI Desktop | Works on Windows | Not available, the cloud machine runs Linux |
| Memory | Your 16 GB, enough with DuckDB | 16 GB, so no advantage |
| Files between sessions | Stay on your disk | An idle machine can be reclaimed |
| Laptop closed | Work stops | Work continues |

Local means the code and data run on your laptop. The model itself still runs on Anthropic's servers, so you need internet, and usage counts towards your plan. You don't need a GPU.

Cloud is useful later for small code-only jobs, such as fixing a test or the README, once the repo is on GitHub.

## Set up (about an hour, plus the download)

1. Install [Python 3.14](https://www.python.org/downloads/), [Git for Windows](https://git-scm.com/downloads/win) and [Power BI Desktop](https://www.microsoft.com/power-platform/products/power-bi/desktop).
2. Install Claude Code. In PowerShell:

   ```powershell
   irm https://claude.ai/install.ps1 | iex
   ```

   Open a new window and run `claude --version`. You need a paid Claude plan or a Console account.

3. Unzip this pack to a short path outside OneDrive, such as `C:\dev\credit-risk-scorecard`. OneDrive can lock or sync large files while the code is running.
4. Set up Python:

   ```powershell
   cd C:\dev\credit-risk-scorecard
   py -3.14 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   git init
   ```

   If PowerShell blocks the activate script, run `Set-ExecutionPolicy -Scope Process RemoteSigned` and try again. It applies to that window only.

5. Download the data from Kaggle. Search for "All Lending Club loan data" and get the accepted loans file, `accepted_2007_to_2018Q4.csv.gz`. If you use the unzipped `.csv`, change `raw_file` in `config/project.yaml`. Check the licence shown on the page.
6. Put the file in `data/raw/`. Leave at least 10 GB of disk free.
7. With the virtual environment still active, run `claude`.

## How to run each session

Start a fresh session for each milestone. It keeps context small and uses less of your limit.

**First session:**

```
Read CLAUDE.md, docs/IMPLEMENTATION_PLAN.md and docs/ARCHITECTURE.md. Do not write code yet. Tell me what you will build in M0, anything in the specs that is unclear or contradictory, and what you need from me.
```

Then run:

```
/milestone M0
```

Carry on with `/milestone M1` up to `/milestone M9`. For M4 to M7, press Shift+Tab until plan mode shows, and read the plan before you approve it.

**After M5 and M7, get an independent check:**

```
Use the model-validator agent to review the project. Show me its findings before changing anything.
```

**When something looks wrong:**

```
This result looks off: [paste it]. Find the cause before changing code. Check leakage, the split and the target definition first.
```

**Before each commit:**

```
Explain this milestone to me as if I have an interview tomorrow. Then ask me five questions one at a time and correct my answers.
```

Don't skip the last one. A risk interviewer will ask why you did something far more than what you used.

## What you must do yourself

- Read the vintage chart and the scorecard points, and say whether they make business sense.
- Choose the final cut-off and write why, in your own words.
- Build the Power BI pages. Claude Code prepares the tables and measures, but you assemble the report.
- Edit the validation note so it sounds like you.

## Files in this pack

| File | Purpose |
|---|---|
| `CLAUDE.md` | Rules Claude Code loads every session |
| `docs/IMPLEMENTATION_PLAN.md` | Milestones, tasks, acceptance checks |
| `docs/ARCHITECTURE.md` | Structure, data flow, module contracts |
| `docs/DATA_SPEC.md` | Population, target, features, leakage |
| `docs/MODEL_SPEC.md` | PD, validation, LGD, ECL and cut-off methods |
| `docs/POWERBI_SPEC.md` | Tables, measures, pages |
| `docs/VALIDATION_NOTE_TEMPLATE.md` | The three-page note to fill with real results |
| `docs/DECISIONS.md`, `PROGRESS.md` | Decision log and status |
| `config/project.yaml` | All parameters |
| `.claude/` | Permissions, `/milestone` command, validator agent |

`.claude` and `.gitignore` start with a dot. If you can't see them in File Explorer, they are still there.
