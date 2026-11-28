"""SADAT dashboards.  Run:  streamlit run app.py"""
import streamlit as st

st.set_page_config(page_title="SADAT Dashboards", page_icon="📊", layout="wide", initial_sidebar_state="expanded")
nav = st.navigation({
    "Dashboards": [
        st.Page("views/job_market.py", title="Job market", icon=":material/work:", default=True),
        st.Page("views/student_grades.py", title="Student grades", icon=":material/school:"),
    ]
})
st.sidebar.caption("SADAT · Faculty of Computers and Information")
nav.run()
