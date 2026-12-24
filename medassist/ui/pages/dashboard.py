from datetime import date, timedelta

import altair as alt
import streamlit as st

from medassist.auth.roles import can
from medassist.reports import cohort
from medassist.ui.common import SYNTHETIC_DATA, current_role, footer_note, get_session_db, stop

st.title("📊 Dashboard")
st.caption("All patients at a glance, computed on this Mac from the encrypted database.")

db = get_session_db()
role = current_role()
frames = cohort.load(db)
if frames is None:
    st.info("No patients yet. Add or import patients on the Patients page.")
    stop()

if not st.session_state.get("dashboard_viewed"):  # one audit entry per session, not per rerun
    db.record_dashboard_view()
    st.session_state["dashboard_viewed"] = True

if frames["patients"]["is_synthetic"].all():
    footer_note(SYNTHETIC_DATA)

# --- Filters -------------------------------------------------------------------
all_conditions = sorted(cohort.active_conditions(frames)["name"].unique()) if not frames["conditions"].empty else []
f1, f2, f3 = st.columns([2, 2, 3])
sexes = f1.multiselect("Sex", sorted(frames["patients"]["sex"].unique()), placeholder="All", key="dash_sex")
oldest = int(frames["patients"]["age"].max())
ages = f2.slider("Age", 0, max(oldest, 1), (0, max(oldest, 1)), key="dash_age")
chosen_conditions = f3.multiselect("With active condition (all of)", all_conditions, placeholder="Any",
                                   key="dash_conditions")
ids = cohort.filter_patients(frames, sexes, ages, chosen_conditions)
data = cohort.restrict(frames, ids)
if not ids:
    st.warning("No patients match these filters.")
    stop()

# --- Headline numbers ------------------------------------------------------------
today = date.today()
year_ago = (today - timedelta(days=365)).isoformat()
soon = (today + timedelta(days=30)).isoformat()
encounters, notes = data["encounters"], data["clinical_notes"]
m = st.columns(4)
m[0].metric("Patients", len(ids))
m[1].metric("Visits in the last year", int((encounters["started_at"].str[:10] >= year_ago).sum())
            if not encounters.empty else 0)
m[2].metric("With an active condition", cohort.active_conditions(data)["patient_id"].nunique()
            if not data["conditions"].empty else 0)
# Only the latest version of each note counts: a follow-up marked done or rescheduled is an
# amendment, and the version it replaced still carries the old date.
current = notes[~notes["id"].isin(notes["amends"].dropna())] if not notes.empty else notes
due = current[current["follow_up"].notna() & current["follow_up"].between(today.isoformat(), soon)] \
    if not current.empty else current
m[3].metric("Follow-ups due in 30 days", len(due))

# --- Charts ----------------------------------------------------------------------
left, right = st.columns(2)
with left:
    st.markdown("**Age and sex**")
    st.altair_chart(alt.Chart(data["patients"]).mark_bar().encode(
        x=alt.X("age:Q", bin=alt.Bin(step=10), title="Age"),
        y=alt.Y("count():Q", title="Patients"),
        color=alt.Color("sex:N", title="Sex"),
    ).properties(height=260), width="stretch")
with right:
    st.markdown("**Most common active conditions**")
    top = cohort.top_counts(cohort.active_conditions(data)["name"]) if not data["conditions"].empty else None
    if top is not None and not top.empty:
        st.altair_chart(alt.Chart(top).mark_bar().encode(
            x=alt.X("count:Q", title="Patients"), y=alt.Y("item:N", sort="-x", title=None),
        ).properties(height=260), width="stretch")
    else:
        st.caption("No active conditions recorded.")

st.markdown("**Visits per month (last 2 years)**")
monthly_visits = cohort.visits_per_month(data)
if not monthly_visits.empty:
    st.altair_chart(alt.Chart(monthly_visits).mark_bar().encode(
        x=alt.X("yearmonth(month):T", title=None), y=alt.Y("visits:Q", title="Visits"),
        color=alt.Color("kind:N", title="Type"),
    ).properties(height=240), width="stretch")
else:
    st.caption("No visits recorded.")

obs = data["observations"]
if not obs.empty:
    st.markdown("**Measurements across patients**")
    names = sorted(obs["name"].unique())
    default = names.index("Systolic blood pressure") if "Systolic blood pressure" in names else 0
    name = st.selectbox("Measurement", names, index=default, key="dash_measurement")
    unit = obs.loc[obs["name"] == name, "unit"].iloc[-1]
    latest, monthly = cohort.measurement(data, name)
    a, b = st.columns(2)
    with a:
        st.caption(f"Each patient's latest value ({unit})" if unit else "Each patient's latest value")
        st.altair_chart(alt.Chart(latest).mark_bar().encode(
            x=alt.X("value:Q", bin=alt.Bin(maxbins=15), title=name), y=alt.Y("count():Q", title="Patients"),
        ).properties(height=220), width="stretch")
    with b:
        st.caption("Monthly median across patients")
        st.altair_chart(alt.Chart(monthly).mark_line(point=True).encode(
            x=alt.X("month:T", title=None), y=alt.Y("median:Q", title=name, scale=alt.Scale(zero=False)),
        ).properties(height=220), width="stretch")

s1, s2 = st.columns(2)
with s1:
    st.markdown("**Most frequent symptoms**")
    symptoms = cohort.top_counts(data["symptoms"]["description"].str.lower()) if not data["symptoms"].empty else None
    if symptoms is not None and not symptoms.empty:
        st.dataframe(symptoms.rename(columns={"item": "Symptom", "count": "Times recorded"}), hide_index=True,
                     width="stretch")
    else:
        st.caption("No symptoms recorded yet. They are added on each patient's Symptoms tab.")
with s2:
    st.markdown("**Most frequent reasons for visits**")
    if not encounters.empty:
        st.dataframe(cohort.top_counts(encounters["reason"]).rename(columns={"item": "Reason", "count": "Visits"}),
                     hide_index=True, width="stretch")

# --- Patient table ---------------------------------------------------------------
st.markdown("**Patients**")
table = cohort.patient_table(data)
search = st.text_input("Filter by name", key="dash_name")
if search:
    table = table[table["Name"].str.contains(search, case=False, regex=False)]
selection = st.dataframe(table, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                         key="dash_table")
st.caption("Select a row to open that patient's record.")
rows = selection.selection.rows if selection else []
if rows:
    st.session_state["patient_choice"] = int(table.iloc[rows[0]]["Patient"])
    st.switch_page("medassist/ui/pages/patients.py")

if can(role, "export_patients"):
    st.download_button("Download this table (CSV)", table.to_csv(index=False), file_name="patients.csv",
                       mime="text/csv", key="dash_csv", on_click=db.record_cohort_export, args=(len(table),))
    st.caption("The CSV file is not encrypted. Keep it on this Mac.")
