import json

import ollama
import streamlit as st

from medassist.auth.roles import can
from medassist.reports import review as record_review
from medassist.reports.builder import build_report
from medassist.reports.pdf import render_pdf
from medassist.ui.common import DECISION_SUPPORT, current_role, footer_note, get_session_db, patient_label, stop
from medassist.ui.report_view import show_report

PERIODS = {3: "3 months", 6: "6 months", 12: "1 year", 24: "2 years", 60: "5 years", 120: "10 years"}

st.title("📄 Health Reports")
footer_note(DECISION_SUPPORT + " Reports are built on this Mac from the patient's record, and the AI "
            "review runs on the local model.")

db = get_session_db()
role = current_role()
patients = db.list_patients()
if not patients:
    st.info("No patients yet. Add or import patients on the Patients page.")
    stop()

by_id = {p["id"]: p for p in patients}
# Start from the patient open on the Patients page, if any.
if st.session_state.get("report_patient") not in by_id:
    st.session_state["report_patient"] = st.session_state.get("patient_choice")
    if st.session_state["report_patient"] not in by_id:
        st.session_state["report_patient"] = None

c1, c2, c3 = st.columns([3, 2, 2])
patient_id = c1.selectbox("Patient", list(by_id), format_func=lambda i: patient_label(by_id[i]),
                          placeholder="Choose a patient", key="report_patient")
months = c2.select_slider("Period", list(PERIODS), value=24, format_func=PERIODS.get, key="report_months")
with_review = c3.toggle("Include an AI review", help="The local model summarises the record, trends and "
                        "concerns, and suggests follow-up and exercise. About 30–60 seconds.", key="report_ai")
if patient_id is None:
    stop()

if st.button("Build report", type="primary", key="build_report"):
    report = build_report(db, patient_id, months=months)
    db.record_view(patient_id, "built a health report")
    if with_review:
        with st.spinner("The local model is reviewing the record..."):
            try:
                report["ai_review"] = record_review.review(report)
            except record_review.ReviewError as e:
                st.warning(f"The AI review failed ({e}); the report is shown without it. Try again.")
            except (ollama.ResponseError, ConnectionError, OSError) as e:
                st.warning(f"The local model isn't available ({e}); the report is shown without an AI review.")
    st.session_state["report"] = report
    st.session_state["report_saved_id"] = None

report = st.session_state.get("report")
if report and report["patient"]["id"] == patient_id:
    saved_id = st.session_state.get("report_saved_id")
    b1, b2, b3 = st.columns(3)
    # The PDF is only built when the button is clicked.
    b1.download_button("Download PDF", lambda: render_pdf(report), file_name=f"health-report-{patient_id}.pdf",
                       mime="application/pdf", key="download_report", type="primary",
                       on_click=db.record_report_download, args=(patient_id, saved_id))
    if saved_id:
        b2.success("Saved to the record.")
    elif b2.button("Save to the record", key="save_report"):
        st.session_state["report_saved_id"] = db.save_report(patient_id, report["title"], report)
        st.rerun()
    review = report.get("ai_review") or {}
    if review.get("rehabilitation_and_exercise") and can(role, "edit_records") and b3.button(
            "Save exercise ideas as a draft note", key="save_exercise_note",
            help="Adds a 'Treatment / exercise plan' note marked as a draft to review."):
        db.add_note(patient_id, "Treatment / exercise plan", "Draft from AI review: to be confirmed",
                    "\n".join(f"- {item}" for item in review["rehabilitation_and_exercise"])
                    + "\n\nSuggested by the local model from the record. Review, adapt and amend this note "
                      "before using it.")
        st.toast("Draft note added. Open the Notes tab on the Patients page to review and amend it.")
    st.divider()
    show_report(report)

saved = db.records("reports", patient_id)
if saved:
    st.divider()
    st.subheader("Saved reports")
    for item in saved:
        stored = json.loads(item["content"])
        with st.expander(f"{item['created_at'][:16].replace('T', ' ')} · {item['title']} · by {item['created_by']}"):
            st.download_button("Download PDF", lambda stored=stored: render_pdf(stored),
                               file_name=f"health-report-{patient_id}-{item['id']}.pdf",
                               mime="application/pdf", key=f"download_saved_{item['id']}",
                               on_click=db.record_report_download, args=(patient_id, item["id"]))
            if st.toggle("Show", key=f"show_saved_{item['id']}"):
                show_report(stored)
