import os, tempfile
from datetime import datetime, timedelta
import numpy as np, pandas as pd
import jobs_db, matching_engine as me, linkedin_jobs_scraper as sc

tmp = tempfile.mkdtemp()
url = f"sqlite:///{tmp}/t.db"
T = datetime(2026, 11, 20, 12, 0)

def job(i, **kw):
    r = {"job_id": str(3900000000 + i), "title": f"Data Analyst {i}", "specialization": "Data Analyst / BI", "company": f"Co{i}",
         "company_country": "Egypt", "job_location": "Cairo, Egypt", "work_mode": "Hybrid", "level": "Junior",
         "years_exp_min": 1.0, "years_exp_max": np.nan, "technical_requirements": "SQL, Python, Power BI, Excel",
         "certifications_mentioned": "", "employment_type": "Full-time", "linkedin_seniority": "Entry level",
         "posted": "2026-11-10", "url": f"http://x/{i}"}
    r.update(kw); return r

# ---- 1. first save inserts, second save upserts (no duplicates, first_seen kept, last_seen moved)
r1 = jobs_db.save_jobs(pd.DataFrame([job(1), job(2), job(3, years_exp_min=np.nan)]), url, ["data analyst"], _now_override=T - timedelta(days=60))
assert r1 == {"seen": 3, "new": 3, "updated": 0}, r1
r2 = jobs_db.save_jobs(pd.DataFrame([job(1, title="Data Analyst 1 (renamed)", technical_requirements="SQL, Python"), job(4)]), url, ["x"], _now_override=T)
assert r2 == {"seen": 2, "new": 1, "updated": 1}, r2
all_ = jobs_db.load_jobs_df(url, max_age_days=None).set_index("job_id")
assert len(all_) == 4
assert all_.loc["3900000001", "title"] == "Data Analyst 1 (renamed)" and all_.loc["3900000001", "technical_requirements"] == "SQL, Python"
assert all_.loc["3900000001", "first_seen_at"] == pd.Timestamp(T - timedelta(days=60))      # kept
assert all_.loc["3900000001", "last_seen_at"] == pd.Timestamp(T)                             # refreshed
assert np.isnan(all_.loc["3900000003", "years_exp_min"])                                     # NaN -> NULL -> NaN

# ---- 2. the engine only sees jobs seen recently (jobs 2 and 3 were last seen 60 days ago)
jobs_db_all = jobs_db.load_jobs_df(url, max_age_days=None)
orig = jobs_db._now; jobs_db._now = lambda: T + timedelta(days=1)
try:
    recent = jobs_db.load_jobs_df(url, max_age_days=30)
finally:
    jobs_db._now = orig
assert sorted(recent["job_id"]) == ["3900000001", "3900000004"], sorted(recent["job_id"])
tr = jobs_db.jobs_per_week(url); assert tr["new_jobs"].sum() == 4 and len(tr) == 2           # two different weeks
st = jobs_db.stats(url); assert st["jobs"] == 4 and st["scrape_runs"] == 2

# ---- 3. friendly errors
try:
    jobs_db.load_jobs_df(f"sqlite:///{tmp}/empty.db"); raise AssertionError("expected an error")
except ValueError as e:
    assert "Run the scraper first" in str(e)
assert "secret" not in jobs_db.describe("postgresql+psycopg2://user:secret@host/db")

# ---- 4. whole path: scraper -> database -> engine, with LinkedIn mocked
card = """<li><div class="base-card job-search-card" data-entity-urn="urn:li:jobPosting:39123456%02d">
<a class="base-card__full-link" href="https://eg.linkedin.com/jobs/view/x-39123456%02d"></a>
<h3 class="base-search-card__title">Data Analyst %d</h3><h4 class="base-search-card__subtitle"><a>Acme%d</a></h4>
<span class="job-search-card__location">Cairo, Egypt</span><time datetime="2026-11-10"></time></div></li>"""
detail = '<div class="show-more-less-html__markup">Hybrid. 1-2 years. SQL, Python, Power BI, Excel, Tableau, AZ-900.</div>'
def fake_get(self, u, params=None, retries=4):
    if "seeMoreJobPostings" in u:
        return "".join(card % (i, i, i, i) for i in range(6)) if params["start"] == 0 else ""
    return detail
sc.Client.get = fake_get
sc.REQUEST_DELAY_RANGE = (0, 0); sc.LONG_PAUSE_EVERY = 0
os.chdir(tmp)
url2 = f"sqlite:///{tmp}/scraped.db"
df = sc.run(keywords=["data analyst"], pages=2, db_url=url2, output="out")
assert df is not None and not os.path.exists("out.xlsx"), "no Excel unless asked"          # database replaces Excel
df = sc.run(keywords=["data analyst"], pages=2, db_url=url2, output="out", export_excel=True)
assert os.path.exists("out.xlsx")
assert jobs_db.stats(url2)["jobs"] == 6 and jobs_db.stats(url2)["scrape_runs"] == 2        # second run updated, did not duplicate
jb = me.load_jobs_db(url2)
assert len(jb) == 6 and jb["relevant"].all() and "Microsoft AZ-900 Azure Fundamentals" in set(df["certifications_mentioned"])
assert set(["skills", "entry", "level"]) <= set(jb.columns) and "Tableau" in jb.loc[0, "skills"]

# unreachable database -> jobs are not lost
sc.run(keywords=["data analyst"], pages=1, db_url="postgresql+psycopg2://u:p@127.0.0.1:1/none", output="fallback")
assert os.path.exists("fallback.xlsx"), "Excel fallback when the database is down"
print("DATABASE TESTS PASSED")
