"""Streamlit entry point: page setup, sign-in, and navigation. Each page lives in medassist/ui/pages/."""

import streamlit as st

from medassist import config
from medassist.auth.roles import can
from medassist.ui.auth import require_login
from medassist.ui.common import render_footer

st.set_page_config(page_title=config.APP_NAME, page_icon="🩺", layout="wide")

PAGES = "medassist/ui/pages"

user = require_login()  # draws the sign-in screen and stops until someone is signed in
role = user["role"]

# Pages a role can't use aren't offered; the database layer enforces the same rules.
pages = [
    ("symptom_check.py", "Symptom Check", "🩺", "use_symptom_check"),
    ("assistant.py", "Assistant", "💬", "use_symptom_check"),
    ("patients.py", "Patients", "🧑‍⚕️", "view_patients"),
    ("reports.py", "Reports", "📄", "view_patients"),
    ("dashboard.py", "Dashboard", "📊", "view_patients"),
    ("literature.py", "Literature", "📚", "use_literature"),
    ("settings.py", "Settings", "⚙️", None),
]
allowed = [(f, t, i) for f, t, i, permission in pages if permission is None or can(role, permission)]
navigation = st.navigation([
    st.Page(f"{PAGES}/{file}", title=title, icon=icon, default=(n == 0))
    for n, (file, title, icon) in enumerate(allowed)
])
st.session_state.pop("_footer_notes", None)  # notes are per page run
navigation.run()
render_footer()  # pages that stop early draw it themselves, through ui.common.stop()
