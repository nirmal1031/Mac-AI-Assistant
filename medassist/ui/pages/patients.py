import json
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from medassist.patients import synthea
from medassist.auth.roles import ROLES
from medassist.patients.db import NOTE_KINDS, SEXES, PatientDBError, age_on
from medassist.patients.keystore import KeystoreError
from medassist.auth.roles import can
from medassist.ui.common import SYNTHETIC_DATA, current_role, footer_note, get_session_db, patient_label, stop

SYNTHEA_DEFAULT = Path.home() / ".cache" / "medassist-dev" / "out" / "csv"
SEVERITIES = ["", "mild", "moderate", "severe"]
VITALS = {  # name -> usual unit, for the quick-entry form
    "Heart rate": "/min", "Systolic blood pressure": "mm[Hg]", "Diastolic blood pressure": "mm[Hg]",
    "Respiratory rate": "/min", "Body temperature": "Cel", "Oxygen saturation": "%",
    "Body weight": "kg", "Body height": "cm", "Pain severity (0-10)": "{score}", "Blood glucose": "mg/dL",
}

st.title("🧑‍⚕️ Patients")
st.caption("Stored encrypted on this Mac (SQLCipher, key in the macOS Keychain). Every view and change "
           "is recorded in the audit log.")

try:
    db = get_session_db()
except PatientDBError as e:
    st.error(f"{e} The key in the Keychain doesn't match this database file.")
    stop()
except KeystoreError as e:
    st.error(str(e))
    stop()
role = current_role()

if db.has_synthetic_patients():
    footer_note(SYNTHETIC_DATA)


def when(value):
    """Short display form of a stored ISO date or timestamp."""
    return str(value or "")[:16].replace("T", " ")


# --- Add or import -----------------------------------------------------------
col_add, col_import = st.columns(2)
with col_add.expander("Add a patient"):
    with st.form("add_patient", clear_on_submit=True):
        first = st.text_input("First name")
        last = st.text_input("Last name")
        born = st.date_input("Date of birth", value=None, min_value=date(1900, 1, 1), max_value=date.today())
        sex = st.selectbox("Sex", SEXES)
        synthetic = st.checkbox("Test record (synthetic)", value=True,
                                help="Development uses synthetic data only. Real and synthetic records "
                                     "can't share a database.")
        if st.form_submit_button("Add patient"):
            if born is None:
                st.error("Enter the date of birth.")
            else:
                try:
                    new_id = db.add_patient(first, last, born, sex, is_synthetic=synthetic)
                    st.session_state["patient_choice"] = new_id  # open the new record
                    st.toast(f"Added {first} {last}.")
                    st.rerun()
                except PatientDBError as e:
                    st.error(str(e))

if can(role, "import_synthetic"):
    with col_import.expander("Import synthetic patients (Synthea)"):
        folder = st.text_input("Synthea CSV folder", value=str(SYNTHEA_DEFAULT), key="synthea_folder")
        limit = st.number_input("At most this many patients", min_value=1, max_value=10000, value=100)
        if st.button("Import", key="synthea_import"):
            try:
                counts = synthea.import_csv(db, folder, max_patients=int(limit))
                st.toast(f"Imported {counts['patients']} patients, {counts['encounters']} visits, "
                         f"{counts['conditions']} conditions and {counts['observations']} measurements.")
                st.rerun()
            except (PatientDBError, OSError) as e:
                st.error(str(e))

# --- Choose a patient --------------------------------------------------------
search = st.text_input("Search patients by name", key="patient_search")
patients = db.list_patients(search)
if not patients:
    st.write("No patients yet. Add one, or import synthetic patients." if not search else "No matches.")
    stop()

ids = [p["id"] for p in patients]
by_id = {p["id"]: p for p in patients}
if st.session_state.get("patient_choice") not in ids:
    st.session_state["patient_choice"] = None  # e.g. filtered out by the search, or deleted
patient_id = st.selectbox(f"Patient ({len(patients)})", ids, format_func=lambda i: patient_label(by_id[i]),
                          placeholder="Choose a patient", key="patient_choice")
if patient_id is None:
    stop()

# Log one "view" per patient per session, not one per rerun.
viewed = st.session_state.setdefault("viewed_patients", set())
if patient_id not in viewed:
    db.record_view(patient_id)
    viewed.add(patient_id)

patient = db.get_patient(patient_id)
st.subheader(f"{patient['first_name']} {patient['last_name']}")

conditions = db.records("conditions", patient_id)
active = [c for c in conditions if not c["resolved"]]
encounters = db.records("encounters", patient_id)
observations = db.records("observations", patient_id)

notes = db.notes(patient_id)
follow_ups = sorted((n for n in notes if n["follow_up"] and n["follow_up"] >= date.today().isoformat()),
                    key=lambda n: n["follow_up"])

tabs = st.tabs(["Overview", "Visits", "Symptoms", "Vitals & labs", "Notes", "Assessments", "Files", "Record"])

with tabs[0]:
    m = st.columns(5)
    m[0].metric("Age", f"{age_on(patient['birth_date'])} y")
    m[1].metric("Sex", patient["sex"])
    m[2].metric("Active conditions", len(active))
    m[3].metric("Last visit", when(encounters[0]["started_at"])[:10] if encounters else "—")
    m[4].metric("Next follow-up", follow_ups[0]["follow_up"] if follow_ups else "—")
    st.markdown("**Active conditions**")
    st.markdown("\n".join(f"- {c['name']} (since {when(c['onset'])[:10]})" for c in active) or "None recorded.")
    if observations:
        latest = {}
        for o in observations:  # newest first, so the first of each name is the latest
            latest.setdefault(o["name"], o)
        st.markdown("**Latest measurements**")
        st.dataframe(pd.DataFrame([{"Measurement": name, "Value": o["value"], "Unit": o["unit"],
                                    "When": when(o["recorded_at"])} for name, o in sorted(latest.items())]),
                     hide_index=True, width="stretch")
    if patient["notes"]:
        st.markdown(f"**Notes:** {patient['notes']}")

with tabs[1]:
    with st.form("add_visit", clear_on_submit=True):
        c = st.columns(3)
        visit_day = c[0].date_input("Date", value=date.today())
        visit_kind = c[1].selectbox("Type", ["ambulatory", "emergency", "inpatient", "urgentcare", "virtual",
                                             "wellness"])
        visit_reason = c[2].text_input("Reason")
        if st.form_submit_button("Add visit"):
            db.add_encounter(patient_id, visit_day.isoformat(), kind=visit_kind, reason=visit_reason)
            st.rerun()
    if encounters:
        st.dataframe(pd.DataFrame([{"When": when(e["started_at"]), "Type": e["kind"], "Reason": e["reason"]}
                                   for e in encounters]), hide_index=True, width="stretch")
    if conditions:
        st.markdown("**Condition history**")
        st.dataframe(pd.DataFrame([{"Condition": c["name"], "Onset": when(c["onset"])[:10],
                                    "Resolved": when(c["resolved"])[:10] or "active"} for c in conditions]),
                     hide_index=True, width="stretch")

with tabs[2]:
    with st.form("add_symptom", clear_on_submit=True):
        description = st.text_area("Symptom")
        severity = st.selectbox("Severity", SEVERITIES)
        if st.form_submit_button("Add symptom"):
            try:
                db.add_symptom(patient_id, description, severity)
                st.rerun()
            except PatientDBError as e:
                st.error(str(e))
    symptoms = db.records("symptoms", patient_id)
    for s in symptoms:
        st.markdown(f"- **{when(s['recorded_at'])}** {s['description']}" + (f" · _{s['severity']}_" if s["severity"] else ""))
    if not symptoms:
        st.caption("No symptoms recorded.")

with tabs[3]:
    with st.form("add_vital", clear_on_submit=True):
        c = st.columns(3)
        vital = c[0].selectbox("Measurement", list(VITALS))
        value = c[1].number_input("Value", value=None, format="%.1f")
        unit = c[2].text_input("Unit (blank for the usual one)")
        if st.form_submit_button("Add measurement"):
            if value is None:
                st.error("Enter a value.")
            else:
                db.add_observation(patient_id, vital, value, unit=unit or VITALS[vital])
                st.rerun()
    names = db.observation_names(patient_id)
    if names:
        chosen = st.selectbox("Show", names, key="vital_chart")
        rows = [o for o in observations if o["name"] == chosen and o["value"] is not None]
        series = pd.DataFrame({"When": pd.to_datetime([o["recorded_at"] for o in rows], utc=True, format="ISO8601"),
                               chosen: [o["value"] for o in rows]}).sort_values("When")
        st.line_chart(series, x="When", y=chosen)
        st.caption(f"{len(rows)} measurements · unit: {rows[0]['unit'] if rows else ''}")
    else:
        st.caption("No measurements recorded.")

with tabs[4]:
    if follow_ups:
        st.markdown("**Upcoming follow-ups**")
        st.markdown("\n".join(f"- **{n['follow_up']}** · {n['title']} ({n['created_by']})" for n in follow_ups))
    with st.expander("Add a note"):
        with st.form("add_note", clear_on_submit=True):
            c = st.columns([2, 3, 2])
            kind = c[0].selectbox("Note type", NOTE_KINDS, key="note_kind")
            title = c[1].text_input("Title", placeholder="e.g. Knee ROM assessment, home exercise plan")
            follow_up = c[2].date_input("Follow-up (optional)", value=None, min_value=date.today())
            body = st.text_area("Note", height=160,
                                placeholder="Findings, measurements, plan, exercises with sets and reps...")
            if st.form_submit_button("Save note"):
                try:
                    db.add_note(patient_id, kind, title, body, follow_up)
                    st.toast("Note saved.")
                    st.rerun()
                except PatientDBError as e:
                    st.error(str(e))
    shown_kinds = st.multiselect("Show", NOTE_KINDS, placeholder="All note types", key="note_filter")
    for note in (n for n in notes if not shown_kinds or n["kind"] in shown_kinds):
        amended = " · amended" if note["history"] else ""
        label = f"{when(note['created_at'])} · {note['kind']} · {note['title']}{amended}"
        with st.expander(label):
            st.caption(f"By {note['created_by']} ({ROLES.get(note['author_role'], note['author_role'])})"
                       + (f" · follow-up {note['follow_up']}" if note["follow_up"] else ""))
            st.markdown(note["body"])
            if note["history"]:
                st.caption(f"Amended: {note['amend_reason']}")
                for old in note["history"]:
                    st.markdown(f"_Earlier version, {when(old['created_at'])} by {old['created_by']}:_")
                    st.text(old["body"])
            with st.form(f"amend_{note['id']}"):
                new_body = st.text_area("Amended text", note["body"], key=f"amend_body_{note['id']}")
                reason = st.text_input("Reason for the amendment", key=f"amend_reason_{note['id']}")
                if st.form_submit_button("Amend note"):
                    try:
                        db.amend_note(note["id"], new_body, reason, follow_up=note["follow_up"])
                        st.toast("Note amended; the earlier version is kept.")
                        st.rerun()
                    except PatientDBError as e:
                        st.error(str(e))
    if not notes:
        st.caption("No notes yet.")

with tabs[5]:
    saved = db.records("assessments", patient_id)
    if not saved:
        st.caption("No saved assessments. Run a Symptom Check and save it to this patient's record.")
    for item in saved:
        result = json.loads(item["result_json"])
        assessed = result.get("assessment") or {}
        with st.expander(f"{when(item['created_at'])} · by {item['created_by']}"):
            st.markdown(f"**Presentation:** {item['presentation']}")
            for flag in result.get("rule_flags", []) + assessed.get("red_flags", []):
                st.error(f"🚨 {flag}")
            if assessed.get("summary"):
                st.write(assessed["summary"])
            for c in assessed.get("possible_conditions", []):
                st.markdown(f"- **{c['name']}** ({c['likelihood']})")
            meds = result.get("medicines")
            if meds:
                st.markdown("**Medicines considered** (no doses; check a current formulary):")
                for entry in meds["conditions"]:
                    names = ", ".join(m["name"] for m in entry["medicines"]) or entry["note"] or "none"
                    st.markdown(f"- If {entry['condition']}: {names}")
            st.caption(f"Model: {item['model']}. Decision support only, not a diagnosis.")

with tabs[6]:
    with st.form("add_file", clear_on_submit=True):
        upload = st.file_uploader("Add a file (image, PDF, report)")
        if st.form_submit_button("Add file to record") and upload is not None:
            db.add_attachment(patient_id, upload.name, upload.type or "application/octet-stream", upload.getvalue())
            st.rerun()
    for f in db.records("attachments", patient_id):
        col_name, col_get = st.columns([4, 1])
        col_name.write(f"{f['filename']} · {when(f['added_at'])}")
        if col_get.button("Open", key=f"open_file_{f['id']}"):
            st.session_state["open_file"] = f["id"]
        if st.session_state.get("open_file") == f["id"]:
            data = db.get_attachment(f["id"])
            if data["mime_type"].startswith("image/"):
                st.image(data["data"], caption=data["filename"])
            st.download_button("Download", data["data"], file_name=data["filename"], mime=data["mime_type"],
                               key=f"download_file_{f['id']}")

with tabs[7]:
    with st.form("edit_patient"):
        c = st.columns(2)
        first = c[0].text_input("First name", patient["first_name"])
        last = c[1].text_input("Last name", patient["last_name"])
        born = c[0].date_input("Date of birth", date.fromisoformat(patient["birth_date"]),
                               min_value=date(1900, 1, 1), max_value=date.today())
        sex = c[1].selectbox("Sex", SEXES, index=SEXES.index(patient["sex"]))
        notes = st.text_area("Notes", patient["notes"])
        if st.form_submit_button("Save changes"):
            changed = {k: v for k, v in {"first_name": first, "last_name": last, "birth_date": born.isoformat(),
                                         "sex": sex, "notes": notes}.items() if v != patient[k]}
            try:
                db.update_patient(patient_id, **changed)
                st.toast("Saved." if changed else "Nothing changed.")
                st.rerun()
            except PatientDBError as e:
                st.error(str(e))

    if can(role, "export_patients"):
        st.markdown("**Export**")
        # Exporting is audited, so the file is only prepared when asked for.
        if st.button("Prepare export (JSON)", key="prepare_export"):
            st.session_state["export"] = (patient_id, json.dumps(db.export_patient(patient_id), indent=2))
        export = st.session_state.get("export")
        if export and export[0] == patient_id:
            st.download_button("Download export", export[1], file_name=f"patient-{patient_id}.json",
                               mime="application/json", key="download_export")
            st.caption("The exported file is not encrypted. Keep it on this Mac.")

    st.markdown("**Audit log**")
    st.dataframe(pd.DataFrame([{"When": when(a["at"]), "User": a["user"], "Action": a["action"],
                                "What": a["entity"], "Detail": a["detail"]} for a in db.audit_log(patient_id)]),
                 hide_index=True, width="stretch")

    if not can(role, "delete_patients"):
        stop()
    st.markdown("**Delete**")
    confirm = st.checkbox("I understand this permanently deletes this patient's record", key="confirm_delete")
    if st.button("Delete patient", type="secondary", disabled=not confirm, key="delete_patient"):
        db.delete_patient(patient_id)
        st.session_state.pop("export", None)
        st.toast("Patient deleted. The audit log keeps a record of the deletion.")
        st.rerun()
