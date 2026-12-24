"""Follow-ups due across patients: overdue first, then today and the days ahead. Each one is a
clinical note with a date (exercise-plan reviews, or any note given a follow-up date)."""

from datetime import date, timedelta

import streamlit as st

from medassist.auth.roles import can
from medassist.patients.db import PatientDBError
from medassist.ui.common import current_role, get_session_db, patient_label

st.title("📅 Follow-ups")

db = get_session_db()
role = current_role()
user = st.session_state["user"]
can_edit = can(role, "edit_records")

c1, c2 = st.columns([2, 3])
mine = c1.toggle("Only the ones I set", value=True, key="fu_mine")
ahead = c2.select_slider("Show", [7, 14, 30, 90], value=14, key="fu_ahead",
                         format_func=lambda d: f"overdue and the next {d} days")
today = date.today()
rows = db.follow_ups(today + timedelta(days=ahead), created_by=user["username"] if mine else None)
if not rows:
    st.info("No follow-ups due. Approving an exercise plan schedules its reviews here, and any clinical note "
            "can be given a follow-up date on the Patients page.")

groups = [("Overdue", [r for r in rows if r["follow_up"] < today.isoformat()]),
          ("Today", [r for r in rows if r["follow_up"] == today.isoformat()]),
          ("Coming up", [r for r in rows if r["follow_up"] > today.isoformat()])]
for heading, items in groups:
    if not items:
        continue
    st.subheader(f"{heading} ({len(items)})")
    for row in items:
        due = date.fromisoformat(row["follow_up"])
        late = (today - due).days
        when = f"{row['follow_up']} · {late} day{'s' if late != 1 else ''} overdue" if late > 0 else row["follow_up"]
        with st.container(border=True):
            info, actions = st.columns([5, 3])
            info.markdown(f"**{row['title']}**  \n{patient_label(row)}  \n{when} · set by {row['created_by']}")
            if info.button("Open the record", key=f"fu_open_{row['id']}"):
                st.session_state["patient_choice"] = row["patient_id"]
                st.switch_page("medassist/ui/pages/patients.py")
            if not can_edit:
                continue
            with actions.popover("Mark as done", use_container_width=True):
                outcome = st.text_area("Outcome (optional)", key=f"fu_outcome_{row['id']}", height=80,
                                       placeholder="e.g. Exercises done most days; progressed to 3 sets.")
                if st.button("Done", key=f"fu_done_{row['id']}", type="primary"):
                    try:
                        db.complete_follow_up(row["id"], outcome)
                    except PatientDBError as e:
                        st.error(str(e))
                    else:
                        st.rerun()
            with actions.popover("Reschedule", use_container_width=True):
                new_date = st.date_input("New date", max(due, today) + timedelta(days=7), min_value=today,
                                         key=f"fu_date_{row['id']}")
                if st.button("Move it", key=f"fu_move_{row['id']}"):
                    try:
                        db.reschedule_follow_up(row["id"], new_date)
                    except PatientDBError as e:
                        st.error(str(e))
                    else:
                        st.rerun()
