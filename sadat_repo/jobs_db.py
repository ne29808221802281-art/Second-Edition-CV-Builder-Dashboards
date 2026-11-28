"""
Shared database layer for SADAT: the scraper WRITES jobs here, the matching engine READS them.

Which database? Set the connection URL in the environment variable SADAT_DB_URL (or pass db_url / --db):
  local test        sqlite:///sadat_jobs.db                                  (default, a single file)
  production        postgresql+psycopg2://user:password@host:5432/sadat      (pip install psycopg2-binary)
Never write the password inside the code. Give the scraper an account that may write the `jobs` and
`scrape_runs` tables, and give the website / engine an account that may only read `jobs`.

Table `jobs`: one row per LinkedIn job id, with the same columns the old Excel file had, plus
  first_seen_at  the first time any scrape saw the job   (gives "new jobs per week" for the dashboard)
  last_seen_at   the last time a scrape saw it           (the engine ignores jobs not seen for MAX_AGE_DAYS)
Table `scrape_runs`: one row per scraper run (when, which keywords, how many jobs, how many new).

Command line helpers:
  python jobs_db.py import jobs.xlsx [--db URL]   load an existing Excel file of jobs into the database
  python jobs_db.py stats [--db URL]              show what is in the database
"""
import argparse
import os
import sys
from datetime import datetime, timedelta, timezone

import pandas as pd
from sqlalchemy import (Column, DateTime, Float, Integer, MetaData, String, Table, Text, bindparam, create_engine,
                        func, inspect, select, update)
from sqlalchemy.engine import make_url

DEFAULT_URL = "sqlite:///sadat_jobs.db"
MAX_AGE_DAYS = 30        # the engine treats a job as gone if no scrape has seen it for this many days
CHUNK = 400

TEXT_COLS = ["title", "specialization", "company", "company_country", "job_location", "work_mode", "level",
             "technical_requirements", "certifications_mentioned", "employment_type", "linkedin_seniority",
             "posted", "url"]
FLOAT_COLS = ["years_exp_min", "years_exp_max"]
JOB_COLUMNS = ["job_id", "title", "specialization", "company", "company_country", "job_location", "work_mode", "level",
               "years_exp_min", "years_exp_max", "technical_requirements", "certifications_mentioned",
               "employment_type", "linkedin_seniority", "posted", "url"]

meta = MetaData()
jobs_table = Table(
    "jobs", meta,
    Column("job_id", String(32), primary_key=True),
    *[Column(c, Text) for c in TEXT_COLS],
    *[Column(c, Float) for c in FLOAT_COLS],
    Column("first_seen_at", DateTime),
    Column("last_seen_at", DateTime, index=True),
)
runs_table = Table(
    "scrape_runs", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("started_at", DateTime), Column("finished_at", DateTime),
    Column("keywords", Text), Column("jobs_seen", Integer), Column("jobs_new", Integer),
)


def resolve_url(url=None):
    u = url or os.environ.get("SADAT_DB_URL") or DEFAULT_URL
    if u.startswith("postgres://"):                       # the older spelling some hosts hand out
        u = "postgresql://" + u[len("postgres://"):]
    return u


def describe(url=None):
    """The connection URL with the password hidden, safe to print."""
    return make_url(resolve_url(url)).render_as_string(hide_password=True)


def get_engine(url=None):
    return create_engine(resolve_url(url), pool_pre_ping=True)


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _clean(df):
    d = df.reindex(columns=JOB_COLUMNS).copy()
    d["job_id"] = d["job_id"].astype(str)
    for c in FLOAT_COLS:
        d[c] = pd.to_numeric(d[c], errors="coerce")
    d = d.astype(object).where(pd.notna(d), None)       # NaN -> NULL
    return d.drop_duplicates(subset=["job_id"])


def save_jobs(df, url=None, keywords=None, started_at=None, _now_override=None):
    """Insert new jobs, refresh the ones already known. Returns {'seen', 'new', 'updated'}."""
    now = _now_override or _now()
    d = _clean(df)
    eng = get_engine(url)
    meta.create_all(eng)
    ids = list(d["job_id"])
    known = set()
    new_rows, upd_rows = [], []
    with eng.begin() as conn:
        for i in range(0, len(ids), CHUNK):
            chunk = ids[i:i + CHUNK]
            known |= {r[0] for r in conn.execute(select(jobs_table.c.job_id).where(jobs_table.c.job_id.in_(chunk)))}
        for rec in d.to_dict("records"):
            if rec["job_id"] in known:
                upd_rows.append({"b_id": rec["job_id"], **{f"v_{c}": rec[c] for c in TEXT_COLS + FLOAT_COLS},
                                 "v_last_seen_at": now})
            else:
                new_rows.append({**rec, "first_seen_at": now, "last_seen_at": now})
        if new_rows:
            conn.execute(jobs_table.insert(), new_rows)
        if upd_rows:
            stmt = (update(jobs_table).where(jobs_table.c.job_id == bindparam("b_id"))
                    .values({**{c: bindparam(f"v_{c}") for c in TEXT_COLS + FLOAT_COLS},
                             "last_seen_at": bindparam("v_last_seen_at")}))
            conn.execute(stmt, upd_rows)
        conn.execute(runs_table.insert(), [{
            "started_at": started_at or now, "finished_at": now,
            "keywords": ", ".join(keywords) if keywords else None,
            "jobs_seen": len(d), "jobs_new": len(new_rows)}])
    return {"seen": len(d), "new": len(new_rows), "updated": len(upd_rows)}


def load_jobs_df(url=None, max_age_days=MAX_AGE_DAYS):
    """Jobs seen within the last max_age_days (None = all), as a DataFrame shaped like the old Excel file."""
    eng = get_engine(url)
    if not inspect(eng).has_table("jobs"):
        raise ValueError(f"No 'jobs' table in {describe(url)}. Run the scraper first (it creates and fills it), "
                         f"or load an Excel file with: python jobs_db.py import jobs.xlsx")
    q = select(jobs_table)
    if max_age_days is not None:
        q = q.where(jobs_table.c.last_seen_at >= _now() - timedelta(days=max_age_days))
    with eng.connect() as conn:
        d = pd.read_sql(q, conn)
    if d.empty:
        raise ValueError(f"The database {describe(url)} has no jobs seen in the last {max_age_days} days. "
                         "Run the scraper again, or raise max_age_days.")
    return d


def jobs_per_week(url=None):
    """New jobs per week (by first_seen_at): the trend line for the job-market dashboard."""
    eng = get_engine(url)
    with eng.connect() as conn:
        d = pd.read_sql(select(jobs_table.c.first_seen_at), conn)
    if d.empty:
        return pd.DataFrame(columns=["week_starting", "new_jobs"])
    w = pd.to_datetime(d["first_seen_at"]).dt.to_period("W").dt.start_time
    return w.value_counts().sort_index().rename_axis("week_starting").reset_index(name="new_jobs")


def import_excel(path, url=None):
    """One-off: load an Excel file written by the old scraper into the database."""
    return save_jobs(pd.read_excel(path), url, keywords=[f"import {os.path.basename(path)}"])


def stats(url=None):
    eng = get_engine(url)
    if not inspect(eng).has_table("jobs"):
        return {"database": describe(url), "jobs": 0}
    with eng.connect() as conn:
        n = conn.execute(select(func.count()).select_from(jobs_table)).scalar()
        lo, hi = conn.execute(select(func.min(jobs_table.c.first_seen_at), func.max(jobs_table.c.last_seen_at))).one()
        runs = conn.execute(select(func.count()).select_from(runs_table)).scalar()
    return {"database": describe(url), "jobs": n, "scrape_runs": runs, "first_seen": lo, "last_seen": hi}


def main(argv=None):
    ap = argparse.ArgumentParser(description="SADAT jobs database helpers")
    ap.add_argument("command", choices=["import", "stats"])
    ap.add_argument("file", nargs="?", help="Excel file for 'import'")
    ap.add_argument("--db", help="connection URL (default: env SADAT_DB_URL, else sqlite:///sadat_jobs.db)")
    a, _ = ap.parse_known_args(argv)
    if a.command == "import":
        if not a.file:
            sys.exit("Usage: python jobs_db.py import jobs.xlsx [--db URL]")
        print(import_excel(a.file, a.db))
    print(stats(a.db))


if __name__ == "__main__":
    main()
