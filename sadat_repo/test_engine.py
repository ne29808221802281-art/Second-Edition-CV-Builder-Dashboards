import json, os, tempfile
import numpy as np, pandas as pd
import matching_engine as me
from recommendation_catalog import actions_for

CH = 3
rows = []
for sid, marks in {"A": [80, 60, 90, 55], "B": [50, 50, 50, 55]}.items():
    for cid, nm, mk in zip(["C1", "C2", "C3", "C4"], ["Databases", "Stats", "Intro DS", "ML"], marks):
        rows.append({"Student_ID": sid, "Course_ID": cid, "Course_Name": nm, "M_Mark": mk, "C_H_Credit_Hours": CH})
grades = pd.DataFrame(rows)
cmap = pd.DataFrame({"Course_ID": ["C1", "C2", "C3", "C4"], "Skill": ["SQL", "SQL", "Python", "Machine Learning"],
                     "rel": [0.9, 0.2, 0.5, 1.0]})

# ---- transcript only, hand-calculated: SQL(A) = (0.9*3*80 + 0.2*3*60)/(0.9*3 + 0.2*3) = 252/3.3
St, P, E = me.build_profiles(grades, cmap)
assert abs(P.at["A", "SQL"] - 252 / 3.3) < 1e-9 and abs(E.at["A", "SQL"] - 3.3) < 1e-9
assert abs(St.at["A", "SQL"] - 252 / 330) < 1e-9                 # evidence >= 3 -> full weight
assert abs(St.at["A", "Python"] - 0.45) < 1e-9                   # evidence 1.5 -> half weight: 0.9 x 0.5
assert abs(St.at["A", "Machine Learning"] - 0.55) < 1e-9

# ---- external evidence through the real CSV reader
tmp = tempfile.mkdtemp()
csv = os.path.join(tmp, "ev.csv")
pd.DataFrame([
    ["A", "certificate_verified", None, "AWS Certified Machine Learning Engineer - Associate", None, None],
    ["A", "online_test", "Azure", None, 80, None],
    ["A", "experience_claimed", "Python", None, None, 18],
    ["A", "self_rating", "SQL", None, 100, None],
], columns=["Student_ID", "Source", "Skill", "Certificate", "Level", "Months"]).to_csv(csv, index=False)
ext = me.load_evidence(csv)
assert set(ext[ext.Source == "certificate_verified"].Skill) == {"AWS", "Machine Learning"}   # cert expanded to skills
skills = ["SQL", "Python", "Machine Learning", "AWS", "Azure"]
S, NUM, DEN, EXTDEN = me.combine_evidence(P, E, ext, ["A", "B"], skills)
col = {s: i for i, s in enumerate(skills)}
assert abs(S.at["A", "Machine Learning"] - (0.55 + 0.9) / 1.9) < 1e-9          # grades 55% + certificate
assert abs(S.at["A", "AWS"] - 0.9) < 1e-9                                       # certificate alone: weight 0.9, level 1
assert abs(S.at["A", "Azure"] - 0.7 * 0.8) < 1e-9                               # test alone: 0.7 x 0.80
assert abs(S.at["A", "Python"] - (0.45 + 0.5 * 1.0) / 1.0) < 1e-9               # grades (half weight) + 18 months claimed
assert abs(S.at["A", "SQL"] - (252 / 330 + 0.3 * 1.0) / 1.3) < 1e-9             # grades + a self-rating (weight 0.3)
assert S.at["B", "AWS"] == 0.0 and abs(S.at["B", "Machine Learning"] - 0.55) < 1e-9
assert abs(me.experience_years(ext, ["A", "B"])["A"] - 1.5) < 1e-9
try:
    bad = os.path.join(tmp, "bad.csv"); pd.DataFrame([["A", "trust_me", "SQL", None, 100, None]],
        columns=["Student_ID", "Source", "Skill", "Certificate", "Level", "Months"]).to_csv(bad, index=False)
    me.load_evidence(bad); raise AssertionError("should have rejected unknown source")
except SystemExit:
    pass

# ---- jobs: 5 entry-level ads (1 year) + one that asks 3 years
def job(i, yrs):
    return {"job_id": str(i), "title": f"ML Eng {i}", "company": f"Co{i}", "specialization": "AI / ML Engineer",
            "level": "Junior" if yrs <= 2 else "Mid", "work_mode": "Hybrid", "url": f"http://x/{i}",
            "skills": ["SQL", "Python", "Machine Learning", "AWS"], "years_exp_min": yrs}
jobs = pd.DataFrame([job(i, 1) for i in range(1, 6)] + [job(6, 3)])
jobs["relevant"] = True
jobs["entry"] = jobs["years_exp_min"] <= me.MAX_YEARS
r = me.run(grades, cmap, jobs, ext, out_dir=tmp)
mA, mB = r["matches"].query("Student_ID == 'A'"), r["matches"].query("Student_ID == 'B'")
assert len(mA) == 6 and len(mB) == 5                       # A has 1.5 years of experience -> may see the 3-year ad; B may not
sA = r["S"].loc["A"]
expected_fit = (sA["SQL"] + sA["Python"] + sA["Machine Learning"] + sA["AWS"]) / 4
assert abs(mA.iloc[0]["Fit%"] - round(100 * expected_fit, 1)) < 0.051, (mA.iloc[0]["Fit%"], expected_fit)

# ---- improvement plan for B (grades only): AWS is untaught -> certificate; Python grade is weak -> revisit + test
plan = r["plans"].query("Student_ID == 'B' and Job_Rank == 1").set_index("Skill")
assert plan.loc["AWS", "Cause"] == "Not covered by the curriculum"
assert abs(plan.loc["AWS", "Est_Fit_Gain_pts"] - 100 * 0.9 / 4) < 0.051                  # 0 -> 0.9 on 1 of 4 skills = 22.5
assert plan.loc["Python", "Cause"] == "Weak grades in related courses"
assert "Revisit Intro DS (your mark 50)" in plan.loc["Python", "Suggested_Actions"]
new_py = (0.25 + 0.7 * 0.8) / max(0.5 + 0.7, 1.0)                                         # test adds weight 0.7, level 0.8
assert abs(plan.loc["Python", "Est_Fit_Gain_pts"] - round(100 * (new_py - 0.25) / 4, 1)) < 0.051

# ---- the example from the brief: weak machine-learning grade -> AWS ML certificate is suggested
acts = actions_for("Machine Learning", "Weak grades in related courses", "ML (your mark 55)")
assert acts[0]["kind"] == "revisit" and "AWS Certified Machine Learning" in acts[1]["name"] and acts[1]["kind"] == "certificate"

# ---- the website file has no names and has the structure the site needs
pub = json.load(open(f"{tmp}/student_results.json"))
j0 = pub["B"]["top_jobs"][0]
assert set(["rank", "title", "company", "fit_pct", "skills", "improve", "url"]) <= set(j0)
assert j0["improve"][0]["actions"] and "Student_Name" not in json.dumps(pub)
for f in ["matching_results.xlsx", "student_improvement_plan.csv", "market_vs_cohort_skills.csv"]:
    assert os.path.exists(f"{tmp}/{f}"), f
print("ENGINE TESTS PASSED")
