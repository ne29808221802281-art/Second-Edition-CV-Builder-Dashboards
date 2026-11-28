# SADAT: graduate-to-job matching system

Matches Sadat Academy graduates with the Egyptian tech job market, shows each student their best jobs, the gaps to close,
and builds an ATS-friendly CV.

## How the parts fit

```
linkedin_jobs_scraper.py  --writes-->  database (jobs_db.py)  --reads-->  matching_engine.py  --writes-->  student_results.json
   (runs LOCALLY only)                 SQLite / PostgreSQL                 + student grades                  |
                                                                           + recommendation_catalog.py       v
                                                                                           website  +  cv_builder.py
```

| File | Role |
|---|---|
| `linkedin_jobs_scraper.py` | Collects job ads (title, company, level, years, skills, certificates). Run on an internal machine, never deployed. |
| `jobs_db.py` | Shared database layer. Scraper writes, engine reads. Keeps first/last seen dates (30-day freshness). |
| `matching_engine.py` | Combines grades, experience, test scores and certificates into skill levels; ranks the top 10 jobs with fit %, gaps and actions. |
| `recommendation_catalog.py` | What to suggest per skill (certificates, free tests, courses, projects). Edited by the academy. |
| `cv_builder.py` | CV form spec, validation, PDF + Word output in 4 designs, ATS checker, optional photo, custom sections. |
| `dashboards/` | Streamlit dashboards: job market and student grades (see `dashboards/README_dashboards.md`). Run on an academy machine only. |
| `sample_data/` | Synthetic examples and the draft course-to-skill map (needs faculty review). |

## Install and test

```bash
pip install -r requirements.txt
python test_scraper.py && python test_jobs_db.py && python test_engine.py && python test_cv_builder.py
```

## Run

```bash
export SADAT_DB_URL="sqlite:///sadat_jobs.db"          # production: postgresql+psycopg2://user:pass@host/sadat
python linkedin_jobs_scraper.py --pages 4 --since month  # fills the jobs table (local machine)
python matching_engine.py --grades <folder of grade files> --skill-map sample_data/Sadat_Course_Skill_Map_DRAFT.xlsx --out results
python cv_builder.py sample_data/sample_cv.json --out cv_out --template modern
```
Run `python <file>.py --help` for every option. Output for the website is `results/student_results.json`
(top roles, top 10 jobs with `fit_pct`, per-skill levels, improvement actions).

## Integration notes for the developer

* **Website reads only results.** `student_results.json` is the only file the site needs; it never needs the raw grades.
* **CV form:** build it from `FORM_SPEC` (`python cv_builder.py --spec`). Call `build_cv(cv_dict, out_dir, job_skills=[...], template=...)`;
  show `ats` results to the student (errors block, warnings advise). Templates: `classic`, `modern`, `europass`, `elegant`.
  `suggest_skills(job)` proposes only skills the student can truthfully claim.
* **Database accounts:** scraper gets write access to `jobs` and `scrape_runs`; the website/engine gets read-only. Never put passwords in code.
* **Catalog:** entries marked "(verified)" were checked; check exam names and prices before showing the rest to students.

## Privacy and legal (read before deploying)

* Student grades are personal data (Egypt Personal Data Protection Law 151/2020): confirm with the academy's legal advisor where they may be stored.
  Never commit real grades or transcripts; `.gitignore` blocks them.
* LinkedIn's terms prohibit scraping. Keep the scraper internal, do not publish scraped data, and show only title, company and link publicly.
* The ATS check is against best practice, not a real ATS. The CV builder supports English text only for now.

## Known limits

Demo marks are random; the course-to-skill map is a draft; PostgreSQL is untested in our sandbox; the public website is not built yet; the two faculty dashboards are in `dashboards/`.
