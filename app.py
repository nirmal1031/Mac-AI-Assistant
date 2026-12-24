"""Streamlit entry point: page setup, sign-in, and navigation. Each page lives in medassist/ui/pages/."""

from datetime import date
from pathlib import Path

import streamlit as st

from medassist import config
from medassist.auth.roles import can
from medassist.ui.auth import require_login
from medassist.ui.common import get_session_db, render_footer

# The app icon (drawn by scripts/make_icon.py), in the browser tab and above the sidebar.
ICON = str(Path(__file__).resolve().parent / "medassist" / "ui" / "assets" / "icon.png")
st.set_page_config(page_title=config.APP_NAME, page_icon=ICON, layout="wide")
st.logo(ICON, size="large")

PAGES = "medassist/ui/pages"

user = require_login()  # draws the sign-in screen and stops until someone is signed in
role = user["role"]

# Pages a role can't use aren't offered; the database layer enforces the same rules.
pages = [
    ("symptom_check.py", "Symptom Check", "🩺", "use_symptom_check"),
    ("assistant.py", "Assistant", "💬", "use_symptom_check"),
    ("patients.py", "Patients", "🧑‍⚕️", "view_patients"),
    ("exercise_plans.py", "Exercise Plans", "🏃", "view_patients"),
    ("follow_ups.py", "Follow-ups", "📅", "view_patients"),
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
# Once per sign-in, remind a clinician of the follow-ups they set that are due or overdue.
if can(role, "view_patients") and not st.session_state.get("_follow_up_reminder"):
    st.session_state["_follow_up_reminder"] = True
    due = get_session_db().follow_ups(date.today(), created_by=user["username"])
    if due:
        st.toast(f"{len(due)} follow-up{'s are' if len(due) != 1 else ' is'} due or overdue. See Follow-ups.",
                 icon="📅")
st.session_state.pop("_footer_notes", None)  # notes are per page run
navigation.run()
render_footer()  # pages that stop early draw it themselves, through ui.common.stop()
