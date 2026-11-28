"""Shared pieces for the SADAT dashboards: settings, data loading, colours, chart styling.

Data locations (override with environment variables):
  SADAT_RESULTS_DIR   folder with the matching engine's CSVs   (default: ./data/results)
  SADAT_GRADES_DIR    folder with the *Student_Grades.xlsx files (default: ./data/grades)
  SADAT_SHOW_NAMES    "1" to show student names in the grades dashboard (default: IDs only)
"""
import glob
import os
import re

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS_DIR = os.environ.get("SADAT_RESULTS_DIR", os.path.join(HERE, "data", "results"))
GRADES_DIR = os.environ.get("SADAT_GRADES_DIR", os.path.join(HERE, "data", "grades"))
SHOW_NAMES = os.environ.get("SADAT_SHOW_NAMES", "0") == "1"
SMALL_CELL = 5                       # groups smaller than this are never shown (privacy)

# ---- colours: validated categorical slots 1-3 (all-pairs), blue sequential ramp, blue<->red diverging pair.
# The charts must read on BOTH a light and a dark Streamlit theme, so every colour used here is a mid-tone that holds >= 3:1
# on either surface, and all text/grid/background colours are left to Streamlit's own theme (st.plotly_chart theme="streamlit").
P = dict(s1="#257de0", s2="#f47230", s3="#00b894", bad="#dc3c3d", ink="#7a7f87", ring="rgba(128,128,128,0.45)",
         ramp_lo="rgba(37,125,224,0.08)", ramp_hi="#1b64be")


def pal():
    return P


def style(fig, height=360, legend=True, margin=None):
    """One look for every chart: transparent surface, thin marks, legend on top. Text and grid colours come from the theme."""
    fig.update_layout(
        height=height, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, Segoe UI, Arial, sans-serif", size=12),
        margin=margin or dict(l=8, r=8, t=28, b=8), showlegend=legend,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0), bargap=0.35,
    )
    fig.update_xaxes(zeroline=False, title_font=dict(size=12))
    fig.update_yaxes(zeroline=False, title_font=dict(size=12))
    return fig


def show(fig, key=None):
    st.plotly_chart(fig, width="stretch", key=key, config={"displaylogo": False, "modeBarButtonsToRemove": ["lasso2d", "select2d"]})


def kpi(col, label, value, help_=None, delta=None):
    col.metric(label, value, delta=delta, help=help_, border=True)


def page_header(title, subtitle):
    st.title(title)
    st.caption(subtitle)


def missing_data(path, what):
    st.error(f"{what} not found in `{path}`.")
    st.markdown("Set the folder with an environment variable (`SADAT_RESULTS_DIR` / `SADAT_GRADES_DIR`) or copy the files there, "
                "then refresh. See `README_dashboards.md`.")
    st.stop()


# ---------------------------------------------------------------------------------------------------- job market data
@st.cache_data(show_spinner=False)
def load_market(results_dir=RESULTS_DIR):
    f1, f2 = os.path.join(results_dir, "market_vs_cohort_skills.csv"), os.path.join(results_dir, "role_summary.csv")
    if not (os.path.exists(f1) and os.path.exists(f2)):
        return None, None, None
    sk = pd.read_csv(f1).rename(columns={"Demand%_entry_level_ads": "Demand_entry", "Demand%_all_levels": "Demand_all",
                                         "Cohort_mean_level%": "Cohort_level", "Cohort_ready%": "Cohort_ready"})
    sk["In_curriculum"] = sk["Curriculum_evidence"] > 0
    roles = pd.read_csv(f2).rename(columns={"Cohort_mean_match%": "Mean_match", "Cohort_median_match%": "Median_match",
                                            "Best_student_match%": "Best_match"})
    rows = []                                   # "Networking 81%, Security Fundamentals 56%" -> one row per role and skill
    for _, r in roles.iterrows():
        for name, pct in re.findall(r"([^,%]+?) (\d+(?:\.\d+)?)%", str(r.get("Core_skills", ""))):
            rows.append({"Role": r["Role"], "Skill": name.strip(), "Share": float(pct)})
    return sk, roles, pd.DataFrame(rows)


# ---------------------------------------------------------------------------------------------------- grades data
GROUPS = ["A", "B", "C", "D", "F"]


@st.cache_data(show_spinner="Reading grade files...")
def load_grades(grades_dir=GRADES_DIR):
    files = sorted(glob.glob(os.path.join(grades_dir, "*Student_Grades.xlsx")))
    if not files:
        return None, None
    long, people = [], []
    for f in files:
        x = pd.ExcelFile(f)
        long.append(x.parse("Grades_Long"))
        w = x.parse("Grades_Wide", usecols=lambda c: c in ("Student_ID", "Student_Name", "Gender", "Major", "Academic_Class"))
        people.append(w)
    g = pd.concat(long, ignore_index=True).rename(columns={"M_Mark": "Mark", "G_Letter_Grade": "Letter", "P_Grade_Points": "Points",
                                                           "C_H_Credit_Hours": "CH", "Academic_Year": "Year"})
    g["Group"] = g["Letter"].astype(str).str[0].where(lambda s: s.isin(GROUPS), "F")
    g["Failed"] = g["Letter"].astype(str).str.startswith("F")
    p = pd.concat(people).drop_duplicates("Student_ID")
    return g, p


def student_table(g, p):
    """One row per student: cumulative GPA (quality points / credit hours), per-year GPA, failed courses."""
    tot = g.groupby("Student_ID").agg(QP=("Quality_Points", "sum"), CH=("CH", "sum"), Failed=("Failed", "sum"), Courses=("Course_ID", "count"))
    tot["GPA"] = tot["QP"] / tot["CH"]
    yr = g.groupby(["Student_ID", "Year"]).apply(lambda d: d["Quality_Points"].sum() / d["CH"].sum(), include_groups=False).unstack()
    yr.columns = [f"GPA_Y{c}" for c in yr.columns]
    return tot.join(yr).join(p.set_index("Student_ID")).reset_index()


def suppress(df, group_col, n_col="n"):
    """Hide any group with fewer than SMALL_CELL students."""
    return df[df[n_col] >= SMALL_CELL]
