"""Student grades dashboard: cohort performance, hardest courses, students who need support."""
import os
import sys

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common as C

g_all, people = C.load_grades()
C.page_header("Student grades", "How the cohort is performing, which courses are hardest, and which students may need support.")
if g_all is None:
    C.missing_data(C.GRADES_DIR, "*Student_Grades.xlsx files")
p = C.pal()
S_all = C.student_table(g_all, people)

# ------------------------------------------------------------------ filters
with st.sidebar:
    st.subheader("Filters")
    years = sorted(g_all["Year"].unique())
    sel_years = st.multiselect("Academic year (course views)", years, default=years, format_func=lambda y: f"Year {y}")
    genders = sorted(S_all["Gender"].dropna().unique())
    sel_gender = st.multiselect("Gender", genders, default=genders)
    thr = st.slider("At-risk below GPA", 1.0, 3.0, 2.0, 0.1, help="Cumulative GPA on the 4.0 scale; below 2.0 is the usual academic-warning line.")
    st.caption(f"Groups with fewer than {C.SMALL_CELL} students are hidden to protect privacy.")

S = S_all[S_all["Gender"].isin(sel_gender)]
g = g_all[g_all["Student_ID"].isin(S["Student_ID"]) & g_all["Year"].isin(sel_years)]
if S.empty or g.empty:
    st.warning("No data for this selection.")
    st.stop()
risk = S[S["GPA"] < thr]

c = st.columns(5)
C.kpi(c[0], "Students", f"{len(S):,}")
C.kpi(c[1], "Average GPA", f"{S['GPA'].mean():.2f}", f"Median {S['GPA'].median():.2f}. Cumulative GPA = quality points / credit hours.")
C.kpi(c[2], "Course pass rate", f"{100 * (1 - g['Failed'].mean()):.1f}%", "Share of course results that are not F")
C.kpi(c[3], "Failed at least one course", f"{100 * (S['Failed'] > 0).mean():.0f}%")
C.kpi(c[4], f"Below {thr:.1f} GPA", f"{len(risk):,}", f"{100 * len(risk) / len(S):.1f}% of students")

tab1, tab2, tab3, tab4 = st.tabs(["Overview", "Courses", "Students at risk", "Student lookup"])

# ------------------------------------------------------------------ overview
with tab1:
    L, R = st.columns(2)
    with L:
        st.markdown("**Cumulative GPA distribution**")
        fig = go.Figure(go.Histogram(x=S["GPA"], xbins=dict(start=0, end=4.0, size=0.2), marker=dict(color=p["s1"], line=dict(color=p["ring"], width=1.5)),
                                     hovertemplate="GPA %{x}: %{y} students<extra></extra>"))
        fig.add_vline(x=S["GPA"].mean(), line=dict(color=p["ink"], width=1.5), annotation_text="average", annotation_position="top right")
        fig.add_vline(x=thr, line=dict(color=p["s2"], dash="dash"), annotation_text="at-risk line", annotation_position="top left")
        fig.update_xaxes(title="GPA (4.0 scale)", range=[0, 4.05]); fig.update_yaxes(title="Students")
        C.show(C.style(fig, height=340, legend=False), "hist")
    with R:
        st.markdown("**GPA by academic year**")
        ycols = [f"GPA_Y{y}" for y in years]
        q = pd.DataFrame({"Year": years, "Mean": [S[c_].mean() for c_ in ycols], "P25": [S[c_].quantile(.25) for c_ in ycols],
                          "P75": [S[c_].quantile(.75) for c_ in ycols]})
        fig = go.Figure()
        fig.add_scatter(x=q["Year"], y=q["P75"], mode="lines", line=dict(width=0), showlegend=False, hoverinfo="skip")
        fig.add_scatter(x=q["Year"], y=q["P25"], mode="lines", line=dict(width=0), fill="tonexty", fillcolor="rgba(37,125,224,0.18)",
                        name="Middle half of students", hoverinfo="skip")
        fig.add_scatter(x=q["Year"], y=q["Mean"], mode="lines+markers", name="Average", line=dict(color=p["s1"], width=2),
                        marker=dict(size=9, color=p["s1"], line=dict(color=p["ring"], width=2)),
                        hovertemplate="Year %{x}<br>Average GPA %{y:.2f}<extra></extra>")
        fig.update_xaxes(title="Academic year", tickvals=years, ticktext=[f"Year {y}" for y in years]); fig.update_yaxes(title="GPA", range=[max(0, round(q["P25"].min() - 0.5, 1)), 4])
        C.show(C.style(fig, height=340), "trend")
    L, R = st.columns(2)
    with L:
        st.markdown("**Grade bands by year**")
        gb = g.groupby(["Year", "Group"]).size().unstack(fill_value=0).reindex(columns=C.GROUPS, fill_value=0)
        gb = gb.div(gb.sum(axis=1), axis=0) * 100
        ramp = {"A": "#1b64be", "B": "#6aabf1", "C": "#b5b9c0", "D": "#f4a3a4", "F": p["bad"]}     # blue = strong, red = failing
        fig = go.Figure()
        for k in C.GROUPS:
            fig.add_bar(y=[f"Year {y}" for y in gb.index], x=gb[k], name=k, orientation="h", marker=dict(color=ramp[k], line=dict(color=p["ring"], width=1.5)),
                        hovertemplate=f"Grade {k}: " + "%{x:.1f}%<extra></extra>")
        fig.update_layout(barmode="stack"); fig.update_xaxes(title="% of results", range=[0, 100], ticksuffix="%")
        fig.update_yaxes(autorange="reversed")
        C.show(C.style(fig, height=300), "bands")
    with R:
        st.markdown("**GPA by gender**")
        cnt = S.groupby("Gender")["GPA"].agg(["count", "mean", "median"]).reset_index()
        cnt = cnt[cnt["count"] >= C.SMALL_CELL]
        if len(cnt) < 2:
            st.info("Only one group is large enough to show; gender comparison is hidden.")
        else:
            fig = go.Figure()
            for i, gn in enumerate(cnt["Gender"]):
                fig.add_box(y=S.loc[S["Gender"] == gn, "GPA"], name=gn, marker=dict(color=[p["s1"], p["s2"], p["s3"]][i]), boxmean=True,
                            hovertemplate="GPA %{y:.2f}<extra>" + gn + "</extra>")
            fig.update_yaxes(title="GPA", range=[0, 4])
            C.show(C.style(fig, height=300), "gender")

# ------------------------------------------------------------------ courses
with tab2:
    cs = g.groupby(["Year", "Course_ID", "Course_Name"]).agg(n=("Student_ID", "count"), Mean=("Mark", "mean"), Median=("Mark", "median"),
                                                              Fail=("Failed", "mean")).reset_index()
    cs["Fail"] *= 100
    cs = C.suppress(cs, "Course_ID")
    L, R = st.columns(2)
    with L:
        st.markdown("**Hardest courses (failure rate)**")
        d = cs.sort_values("Fail", ascending=False).head(12).iloc[::-1]
        fig = go.Figure(go.Bar(y=d["Course_Name"], x=d["Fail"], orientation="h", marker=dict(color=p["s2"], cornerradius=4),
                               customdata=d[["Year", "Mean"]].values,
                               hovertemplate="<b>%{y}</b> (Year %{customdata[0]})<br>Failed: %{x:.1f}%<br>Average mark: %{customdata[1]:.1f}<extra></extra>"))
        fig.update_yaxes(categoryorder="array", categoryarray=list(d["Course_Name"])); fig.update_xaxes(title="% of students who failed", ticksuffix="%")
        C.show(C.style(fig, height=400, legend=False), "fail")
    with R:
        st.markdown("**Average mark vs failure rate**")
        fig = go.Figure(go.Scatter(x=cs["Mean"], y=cs["Fail"], mode="markers", text=cs["Course_Name"], customdata=cs["Year"],
                                   marker=dict(size=12, color=p["s1"], line=dict(color=p["ring"], width=2)),
                                   hovertemplate="<b>%{text}</b> (Year %{customdata})<br>Average mark: %{x:.1f}<br>Failed: %{y:.1f}%<extra></extra>"))
        for k, (_, r) in enumerate(cs.sort_values("Fail", ascending=False).head(3).reset_index(drop=True).iterrows()):
            fig.add_annotation(x=r["Mean"], y=r["Fail"], text=r["Course_Name"], showarrow=False, yshift=[14, -14, 30][k], font=dict(size=11))
        fig.update_xaxes(title="Average mark"); fig.update_yaxes(title="% failed", ticksuffix="%", rangemode="tozero")
        C.show(C.style(fig, height=400, legend=False), "scatter")
    st.markdown("**One course in detail**")
    names = cs.sort_values(["Year", "Course_ID"])
    pick = st.selectbox("Course", names["Course_Name"].tolist(), format_func=lambda n: f"Year {int(names.loc[names['Course_Name'] == n, 'Year'].iloc[0])} · {n}")
    cg = g[g["Course_Name"] == pick]
    a, b, c2 = st.columns(3)
    C.kpi(a, "Average mark", f"{cg['Mark'].mean():.1f}"); C.kpi(b, "Median", f"{cg['Mark'].median():.1f}"); C.kpi(c2, "Failed", f"{100 * cg['Failed'].mean():.1f}%")
    fig = go.Figure(go.Histogram(x=cg["Mark"], xbins=dict(start=30, end=100, size=2.5), marker=dict(color=p["s1"], line=dict(color=p["ring"], width=1.5)),
                                 hovertemplate="Marks %{x}: %{y} students<extra></extra>"))
    fig.add_vline(x=50, line=dict(color=p["s2"], dash="dash"), annotation_text="pass mark")
    fig.update_xaxes(title="Mark"); fig.update_yaxes(title="Students")
    C.show(C.style(fig, height=280, legend=False), "course_hist")

# ------------------------------------------------------------------ at risk
roles_path = os.path.join(C.RESULTS_DIR, "student_summary.csv")
summ = pd.read_csv(roles_path).set_index("Student_ID") if os.path.exists(roles_path) else None
with tab3:
    st.markdown(f"**{len(risk):,} students below GPA {thr:.1f}**" if len(risk) else "No student is below this GPA.")
    if len(risk):
        L, R = st.columns([2, 3])
        with L:
            bins = pd.cut(S["Failed"], [-1, 0, 1, 2, 100], labels=["0", "1", "2", "3 or more"]).value_counts().reindex(["0", "1", "2", "3 or more"])
            fig = go.Figure(go.Bar(x=bins.index, y=bins.values, marker=dict(color=p["s1"], cornerradius=4), hovertemplate="%{x} failed: %{y} students<extra></extra>"))
            fig.update_xaxes(title="Courses failed"); fig.update_yaxes(title="Students")
            st.markdown("**Failed courses per student (all selected)**")
            C.show(C.style(fig, height=300, legend=False), "nfail")
        with R:
            worst = g[g["Student_ID"].isin(risk["Student_ID"])].sort_values("Mark").groupby("Student_ID").head(3).groupby("Student_ID")["Course_Name"].apply(", ".join)
            t = risk.set_index("Student_ID")[["GPA", "Failed"]].join(worst.rename("Weakest courses"))
            yc = [c_ for c_ in S.columns if c_.startswith("GPA_Y")]
            t["GPA change (first to last year)"] = (risk.set_index("Student_ID")[yc].iloc[:, -1] - risk.set_index("Student_ID")[yc].iloc[:, 0])
            if summ is not None:
                t = t.join(summ[["Role1", "Role1_Match%"]].rename(columns={"Role1": "Best-fit role", "Role1_Match%": "Match %"}))
            if C.SHOW_NAMES:
                t = t.join(risk.set_index("Student_ID")["Student_Name"]); t = t[["Student_Name"] + [c_ for c_ in t.columns if c_ != "Student_Name"]]
            t = t.sort_values("GPA").reset_index()
            st.dataframe(t, width="stretch", hide_index=True, height=340, column_config={
                "GPA": st.column_config.NumberColumn(format="%.2f"), "GPA change (first to last year)": st.column_config.NumberColumn(format="%+.2f"),
                "Match %": st.column_config.NumberColumn(format="%.1f")})
            st.download_button("Download this list (CSV)", t.to_csv(index=False).encode("utf-8-sig"), "sadat_students_at_risk.csv", "text/csv")
        st.caption("Contains student IDs: use it for advising only and keep the file inside the academy." + ("" if C.SHOW_NAMES else " Names are hidden by default."))

# ------------------------------------------------------------------ one student
with tab4:
    sid = st.selectbox("Student ID", S["Student_ID"].tolist())
    row = S[S["Student_ID"] == sid].iloc[0]
    pct = 100 * (S["GPA"] < row["GPA"]).mean()
    a, b, c2, d2 = st.columns(4)
    C.kpi(a, "Cumulative GPA", f"{row['GPA']:.2f}"); C.kpi(b, "Position in cohort", f"top {max(1, round(100 - pct))}%", "Share of students with a higher GPA, rounded")
    C.kpi(c2, "Courses failed", f"{int(row['Failed'])}")
    if summ is not None and sid in summ.index:
        C.kpi(d2, "Best-fit role", summ.loc[sid, "Role1"], f"{summ.loc[sid, 'Role1_Match%']:.1f}% match")
    if C.SHOW_NAMES:
        st.caption(f"{row['Student_Name']} · {row['Gender']}")
    sg = g_all[g_all["Student_ID"] == sid].merge(g_all.groupby("Course_ID")["Mark"].mean().rename("Cohort"), on="Course_ID").sort_values(["Year", "Course_ID"])
    sg = sg.reset_index(drop=True)
    fig = go.Figure()
    for yv, d_ in sg.groupby("Year"):                     # alternate shaded bands = academic years
        if yv % 2 == 1:
            fig.add_vrect(x0=d_.index.min() - .5, x1=d_.index.max() + .5, fillcolor="rgba(128,128,128,0.10)", line_width=0)
        fig.add_annotation(x=(d_.index.min() + d_.index.max()) / 2, y=1.04, yref="paper", text=f"Year {yv}", showarrow=False, font=dict(size=11))
    fig.add_bar(x=sg.index, y=sg["Mark"], name="This student", marker=dict(color=p["s1"], cornerradius=3), customdata=sg[["Course_Name", "Cohort"]].values,
                hovertemplate="<b>%{customdata[0]}</b><br>Mark: %{y:.1f}<br>Cohort average: %{customdata[1]:.1f}<extra></extra>")
    fig.add_scatter(x=sg.index, y=sg["Cohort"], mode="markers", name="Cohort average", hoverinfo="skip",
                    marker=dict(symbol="diamond", size=8, color=p["ink"], line=dict(color=p["ring"], width=1.5)))
    fig.add_hline(y=50, line=dict(color=p["s2"], dash="dash"))
    fig.update_yaxes(title="Mark (pass mark 50, dashed)", range=[0, 100]); fig.update_xaxes(showticklabels=False, title="Courses in study order: hover a bar for the course name")
    C.show(C.style(fig, height=420), "student")
