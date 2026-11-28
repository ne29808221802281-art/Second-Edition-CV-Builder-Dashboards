"""Job market dashboard: what employers ask for, what the cohort can do, and which roles fit best."""
import os
import sys

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common as C

sk, roles, role_sk = C.load_market()
C.page_header("Job market", "What Egyptian employers ask for, what the graduating cohort can do today, and where the gaps are.")
if sk is None:
    C.missing_data(C.RESULTS_DIR, "market_vs_cohort_skills.csv and role_summary.csv")
p = C.pal()

# ------------------------------------------------------------------ filters (sidebar)
with st.sidebar:
    st.subheader("Filters")
    basis = st.radio("Demand measured on", ["Entry-level ads", "All levels"], help="Share of job ads that mention the skill. "
                     "Entry-level ads (intern/junior) are what a graduate can apply to.")
    dcol = "Demand_entry" if basis == "Entry-level ads" else "Demand_all"
    top_n = st.slider("Skills shown in charts", 5, 40, 15)
    min_d = st.slider("Minimum demand (%)", 0, 40, 0)
    cov = st.multiselect("Curriculum coverage", ["Taught in the curriculum", "Not taught"], default=["Taught in the curriculum", "Not taught"])
    q = st.text_input("Search a skill", placeholder="e.g. SQL")

f = sk.copy()
f["Demand"] = f[dcol]
f = f[f["Demand"] >= min_d]
f = f[f["In_curriculum"].map({True: "Taught in the curriculum", False: "Not taught"}).isin(cov)]
if q:
    f = f[f["Skill"].str.contains(q, case=False, regex=False)]
if f.empty:
    st.warning("No skill matches these filters.")
    st.stop()
f["Coverage"] = f["In_curriculum"].map({True: "Taught in the curriculum", False: "Not taught"})
COL = {"Taught in the curriculum": p["s1"], "Not taught": p["s2"]}

# ------------------------------------------------------------------ headline numbers
top = f.sort_values("Demand", ascending=False).iloc[0]
gap = f.sort_values("Gap_score", ascending=False).iloc[0]
untaught = int(((sk[dcol] >= 10) & (~sk["In_curriculum"])).sum())
ten = sk.sort_values(dcol, ascending=False).head(10)
c = st.columns(4)
C.kpi(c[0], "Most requested skill", top["Skill"], f"{top['Demand']:.1f}% of {basis.lower()} mention it")
C.kpi(c[1], "Biggest gap", gap["Skill"], f"Gap score {gap['Gap_score']:.1f} = demand x share of the cohort not yet ready")
C.kpi(c[2], "In demand, not taught", f"{untaught} skills", "Skills mentioned in 10%+ of ads that no course covers")
C.kpi(c[3], "Cohort ready on top-10 skills", f"{ten['Cohort_ready'].mean():.0f}%", "Average share of students at 50%+ level on the ten most requested skills")

tab1, tab2, tab3, tab4 = st.tabs(["Skills in demand", "Gap analysis", "Roles", "Data table"])

# ------------------------------------------------------------------ tab 1: demand vs cohort level
with tab1:
    d = f.sort_values("Demand", ascending=False).head(top_n).iloc[::-1]
    fig = go.Figure()
    for k, grp in d.groupby("Coverage"):
        fig.add_bar(y=grp["Skill"], x=grp["Demand"], orientation="h", name=k, marker=dict(color=COL[k], cornerradius=4),
                    hovertemplate="<b>%{y}</b><br>Demand: %{x:.1f}% of ads<extra></extra>")
    fig.add_scatter(y=d["Skill"], x=d["Cohort_level"], mode="markers", name="Cohort average level",
                    marker=dict(symbol="diamond", size=10, color=p["ink"], line=dict(color=p["ring"], width=2)),
                    hovertemplate="<b>%{y}</b><br>Cohort average level: %{x:.1f}%<extra></extra>")
    fig.update_xaxes(title="% of job ads  /  cohort level (%)", ticksuffix="%")
    fig.update_yaxes(categoryorder="array", categoryarray=list(d["Skill"]))
    C.show(C.style(fig, height=max(340, 24 * len(d) + 90)), "demand")
    st.caption(f"Bars: how often employers ask for the skill ({basis.lower()}). Diamonds: the cohort's average level on it. "
               "A long bar with a diamond far to its left is a skill employers want and graduates do not yet show.")

# ------------------------------------------------------------------ tab 2: gaps
with tab2:
    L, R = st.columns([3, 2])
    with L:
        st.markdown("**Demand vs cohort readiness**")
        fig = go.Figure()
        for k, grp in f.groupby("Coverage"):
            fig.add_scatter(x=grp["Demand"], y=grp["Cohort_ready"], mode="markers", name=k, text=grp["Skill"],
                            customdata=grp[["Gap_score", "Cohort_level"]].values,
                            marker=dict(size=11, color=COL[k], line=dict(color=p["ring"], width=2), opacity=.95),
                            hovertemplate="<b>%{text}</b><br>Demand: %{x:.1f}%<br>Students ready: %{y:.1f}%<br>"
                                          "Gap score: %{customdata[0]:.1f}<extra></extra>")
        lab = f.sort_values("Gap_score", ascending=False).head(5).reset_index(drop=True)
        for i, r in lab.iterrows():                       # alternate above / below so neighbouring labels do not collide
            fig.add_annotation(x=r["Demand"], y=r["Cohort_ready"], text=r["Skill"], showarrow=False,
                               yshift=[18, -18, 34, -34, 50][i], xshift=0, font=dict(size=11))
        fig.add_vline(x=max(10, f["Demand"].median()), line=dict(color=p["ring"], dash="dot"))
        fig.update_xaxes(title="Demand (% of ads)", ticksuffix="%")
        fig.update_yaxes(title="Students ready (% at 50%+ level)", ticksuffix="%", range=[-14, 108])
        C.show(C.style(fig, height=430), "scatter")
    with R:
        st.markdown("**Largest gaps**")
        g = f.sort_values("Gap_score", ascending=False).head(min(top_n, 12)).iloc[::-1]
        fig = go.Figure(go.Bar(y=g["Skill"], x=g["Gap_score"], orientation="h", marker=dict(color=[COL[k] for k in g["Coverage"]], cornerradius=4),
                               hovertemplate="<b>%{y}</b><br>Gap score: %{x:.1f}<extra></extra>"))
        fig.update_yaxes(categoryorder="array", categoryarray=list(g["Skill"])); fig.update_xaxes(title="Gap score")
        C.show(C.style(fig, height=430, legend=False), "gaps")
    st.caption("Bottom-right = in demand and few students ready (urgent). Gap score = entry-level demand x the share of students not yet ready. Blue skills are taught; orange skills are in demand "
               "but no course covers them, so the fix is a curriculum or extra-training decision, not a student one.")
    pick = st.selectbox("Look at one skill", f.sort_values("Gap_score", ascending=False)["Skill"].tolist())
    r = sk[sk["Skill"] == pick].iloc[0]
    a, b, c2, d2 = st.columns(4)
    C.kpi(a, "Demand (entry level)", f"{r['Demand_entry']:.1f}%")
    C.kpi(b, "Demand (all levels)", f"{r['Demand_all']:.1f}%")
    C.kpi(c2, "Cohort average level", f"{r['Cohort_level']:.1f}%")
    C.kpi(d2, "Students ready", f"{r['Cohort_ready']:.1f}%")
    try:
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        import recommendation_catalog as RC
        acts = RC.actions_for(pick, "Not covered by the curriculum" if not r["In_curriculum"] else "Only partly covered")
        st.markdown("**Suggested ways to close it:** " + " · ".join(x["text"] for x in acts))
    except Exception:
        pass

# ------------------------------------------------------------------ tab 3: roles
with tab3:
    chosen = st.multiselect("Roles", roles["Role"].tolist(), default=roles["Role"].tolist())
    rr = roles[roles["Role"].isin(chosen)].sort_values("Mean_match")
    if rr.empty:
        st.info("Pick at least one role.")
    else:
        fig = go.Figure()
        fig.add_bar(y=rr["Role"], x=rr["Mean_match"], orientation="h", name="Cohort average match", marker=dict(color=p["s1"], cornerradius=4),
                    customdata=rr[["Median_match", "Ads_used", "Entry_level_ads"]].values,
                    hovertemplate="<b>%{y}</b><br>Average match: %{x:.1f}%<br>Median: %{customdata[0]:.1f}%<br>"
                                  "Ads used: %{customdata[1]} (%{customdata[2]} entry-level)<extra></extra>")
        fig.add_scatter(y=rr["Role"], x=rr["Best_match"], mode="markers", name="Best student",
                        marker=dict(symbol="diamond", size=10, color=p["ink"], line=dict(color=p["ring"], width=2)),
                        hovertemplate="<b>%{y}</b><br>Best student: %{x:.1f}%<extra></extra>")
        fig.update_xaxes(title="Match with the role (%)", range=[0, 100], ticksuffix="%")
        fig.update_yaxes(categoryorder="array", categoryarray=list(rr["Role"]))
        C.show(C.style(fig, height=max(300, 44 * len(rr) + 90)), "roles")
        one = st.selectbox("What does this role ask for?", rr.sort_values("Mean_match", ascending=False)["Role"].tolist())
        info = roles[roles["Role"] == one].iloc[0]
        s = role_sk[role_sk["Role"] == one].sort_values("Share")
        L, R = st.columns([3, 2])
        with L:
            fig = go.Figure(go.Bar(y=s["Skill"], x=s["Share"], orientation="h", marker=dict(color=p["s1"], cornerradius=4),
                                   hovertemplate="<b>%{y}</b><br>%{x:.0f}% of this role's ads<extra></extra>"))
            fig.update_xaxes(title="% of this role's ads", ticksuffix="%", range=[0, 100])
            fig.update_yaxes(categoryorder="array", categoryarray=list(s["Skill"]))
            C.show(C.style(fig, height=max(260, 28 * len(s) + 80), legend=False), "role_skills")
        with R:
            C.kpi(st, "Ads analysed", f"{int(info['Ads_used'])}", f"{int(info['Entry_level_ads'])} of them entry-level")
            C.kpi(st, "Cohort average match", f"{info['Mean_match']:.1f}%")
            st.caption(f"Basis: {info['Basis']}.")
            if info["Entry_level_ads"] < 10:
                st.warning("Few entry-level ads for this role: treat the numbers as indicative.")
        st.markdown("**All roles side by side**")
        top_sk = role_sk.groupby("Skill")["Share"].sum().sort_values(ascending=False).head(14).index
        m = role_sk[role_sk["Role"].isin(chosen) & role_sk["Skill"].isin(top_sk)].pivot_table(index="Role", columns="Skill", values="Share")
        m = m.reindex(columns=[s_ for s_ in top_sk if s_ in m.columns])
        fig = go.Figure(go.Heatmap(z=m.values, x=m.columns, y=m.index, colorscale=[[0, p["ramp_lo"]], [1, p["ramp_hi"]]], zmin=0, zmax=100,
                                   xgap=2, ygap=2, colorbar=dict(title="% of ads", ticksuffix="%", len=.8, thickness=10),
                                   hovertemplate="<b>%{y}</b><br>%{x}: %{z:.0f}% of ads<extra></extra>", hoverongaps=False))
        fig.update_xaxes(side="top", tickangle=-35)
        fig.update_yaxes(autorange="reversed")
        C.show(C.style(fig, height=max(280, 40 * len(m) + 150), legend=False, margin=dict(l=8, r=8, t=90, b=8)), "heat")
        st.caption("Blank cell = the skill is not among that role's core requirements (mentioned in under 10% of its ads).")

# ------------------------------------------------------------------ tab 4: table
with tab4:
    t = f[["Skill", "Coverage", "Demand_entry", "Demand_all", "Cohort_level", "Cohort_ready", "Gap_score"]].sort_values("Gap_score", ascending=False)
    st.dataframe(t, width="stretch", hide_index=True, column_config={
        "Demand_entry": st.column_config.ProgressColumn("Demand, entry-level (%)", min_value=0, max_value=50, format="%.1f"),
        "Demand_all": st.column_config.ProgressColumn("Demand, all levels (%)", min_value=0, max_value=50, format="%.1f"),
        "Cohort_level": st.column_config.NumberColumn("Cohort avg level (%)", format="%.1f"),
        "Cohort_ready": st.column_config.NumberColumn("Students ready (%)", format="%.1f"),
        "Gap_score": st.column_config.ProgressColumn("Gap score", min_value=0, max_value=40, format="%.1f")})
    st.download_button("Download this table (CSV)", t.to_csv(index=False).encode("utf-8-sig"), "sadat_skill_gaps.csv", "text/csv")
