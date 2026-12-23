"""Streamlit entry point: page setup and navigation. Each page lives in medassist/ui/pages/."""

import streamlit as st

from medassist import config

st.set_page_config(page_title=config.APP_NAME, page_icon="🩺", layout="wide")

PAGES = "medassist/ui/pages"

navigation = st.navigation([
    st.Page(f"{PAGES}/symptom_check.py", title="Symptom Check", icon="🩺", default=True),
    st.Page(f"{PAGES}/assistant.py", title="Assistant", icon="💬"),
    st.Page(f"{PAGES}/patients.py", title="Patients", icon="🧑‍⚕️"),
    st.Page(f"{PAGES}/reports.py", title="Reports", icon="📄"),
    st.Page(f"{PAGES}/dashboard.py", title="Dashboard", icon="📊"),
    st.Page(f"{PAGES}/literature.py", title="Literature", icon="📚"),
    st.Page(f"{PAGES}/settings.py", title="Settings", icon="⚙️"),
])
navigation.run()
