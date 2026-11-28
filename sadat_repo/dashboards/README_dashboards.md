# SADAT dashboards (Streamlit)

Two interactive dashboards for the faculty:

* **Job market** - what employers ask for, what the cohort can do, gaps, roles. Reads `market_vs_cohort_skills.csv` and `role_summary.csv`
  (written by `matching_engine.py`).
* **Student grades** - GPA, grade bands, hardest courses, students at risk, single-student view. Reads the `*Student_Grades.xlsx` files.
  Optionally reads `student_summary.csv` to show each student's best-fit role.

## Run
```bash
pip install -r requirements.txt
streamlit run app.py
```
Open http://localhost:8501. Works in light and dark theme.

## Where the data comes from
| Setting (environment variable) | Default | Holds |
|---|---|---|
| `SADAT_RESULTS_DIR` | `./data/results` | `market_vs_cohort_skills.csv`, `role_summary.csv`, (optional) `student_summary.csv` |
| `SADAT_GRADES_DIR` | `./data/grades` | the four `Sadat_Year_N_Student_Grades.xlsx` files |
| `SADAT_SHOW_NAMES` | `0` | set to `1` to show student names (IDs only by default) |

Refresh the market data by re-running the matching engine; the dashboards read the new CSVs on the next page reload
(restart the app if you replace the grade files, they are cached).

## Privacy
* The grades dashboard contains personal data. **Run it only on an academy machine or an access-controlled server**; do not deploy it publicly
  and do not commit grade files (the repository `.gitignore` blocks them).
* Groups with fewer than 5 students are hidden. Names are hidden unless `SADAT_SHOW_NAMES=1`.
* The job-market dashboard has no student-level data apart from the optional per-student role in the lookup tab.

## How the numbers are defined
* **Demand** = share of job ads that mention the skill (entry-level ads or all levels).
* **Cohort level / ready** = average skill level, and share of students at 50%+ level, from the matching engine.
* **Gap score** = entry-level demand x share of students not yet ready.
* **Cumulative GPA** = total quality points / total credit hours. Course "failed" = letter grade F.
* "Taught in the curriculum" = the draft course-to-skill map links at least one course to the skill; it needs faculty review.

## Files
`app.py` navigation · `common.py` data loading, colours, chart style · `views/job_market.py` · `views/student_grades.py` · `.streamlit/config.toml`.
