import streamlit as st

from medassist import config
from medassist.core import assessment, medicines, models, red_flags, safety
from medassist.patients.db import PatientDBError
from medassist.patients.keystore import KeystoreError
from medassist.auth.roles import can
from medassist.ui.common import DECISION_SUPPORT, current_role, footer_note, get_library, get_session_db, patient_label
from medassist.voice import transcribe

LIKELIHOOD_BADGE = {"high": "🔴 High", "moderate": "🟠 Moderate", "low": "🟢 Low"}
ROLE_LABEL = {"first-line": "First-line", "alternative": "Alternative", "symptom relief": "Symptom relief",
              "add-on": "Add-on"}
MEDICINES_NOTICE = ("No doses are shown. Before prescribing, check the dose, allergies, interactions, kidney and "
                    "liver function, pregnancy and local guidelines in a current formulary.")

st.title("🩺 Symptom Check")
footer_note(DECISION_SUPPORT + " Use synthetic or de-identified data during development.")

st.session_state.setdefault("symptom_text", "")
st.session_state.setdefault("transcribed_audio", set())

# --- Patient context -------------------------------------------------------
col_age, col_sex, col_duration = st.columns(3)
age = col_age.number_input("Age (years)", min_value=0, max_value=120, value=None, step=1)
sex = col_sex.selectbox("Sex", ["", "Female", "Male", "Other"], index=0)
duration = col_duration.text_input("Duration", placeholder="e.g. 3 days")

# --- Voice -----------------------------------------------------------------
# Placed above the text box so a transcript can be added to it before it is drawn.
recording = st.audio_input("Describe symptoms by voice (transcribed on this Mac)")
if recording is not None:
    with st.spinner("Transcribing..."):
        try:
            text = transcribe.transcribe_once(recording.getvalue(), st.session_state["transcribed_audio"])
        except transcribe.TranscriptionUnavailable as e:
            st.error(str(e))
        except Exception as e:
            st.error(f"Could not transcribe the recording: {e}. Please record again.")
        else:
            if text:
                existing = st.session_state["symptom_text"].strip()
                st.session_state["symptom_text"] = f"{existing}\n{text}".strip()

# --- Text and images -------------------------------------------------------
st.text_area(
    "Symptoms and history",
    key="symptom_text",
    height=160,
    placeholder="e.g. 45-year-old with productive cough, fever 38.5°C and right-sided chest pain on breathing in.",
)
uploads = st.file_uploader(
    "Clinical images (optional)", type=["png", "jpg", "jpeg"], accept_multiple_files=True,
)
if uploads:
    st.image([u.getvalue() for u in uploads], width=160)

# --- Assessment ------------------------------------------------------------
deep_reasoning = st.toggle(
    "Deeper reasoning (slower)",
    help="The model thinks the case through before answering. Often catches more conditions, "
         "but takes a few minutes instead of about one.",
)
if st.button("Analyze", type="primary", disabled=not st.session_state["symptom_text"].strip()):
    description = st.session_state["symptom_text"]
    result = {"flags": red_flags.screen(description), "assessment": None, "error": None, "notice": None,
              "sources": [], "presentation": description, "context": {"age": age, "sex": sex, "duration": duration},
              "saved_to": None, "medicines": None, "medicines_error": None}

    # Evidence comes from the local library only; the description is never searched online.
    try:
        library = get_library()
        if library.count():
            result["sources"] = library.search(description, k=config.SOURCES_PER_ASSESSMENT)
    except Exception as e:
        result["notice"] = f"The literature library couldn't be searched ({e}); assessing without it."

    images = [u.getvalue() for u in uploads or []]
    if images and not assessment.supports_vision():
        result["notice"] = "The local model can't read images, so the images were not analyzed."
        images = []

    wait_note = " (deeper reasoning: this takes a few minutes)" if deep_reasoning else ""
    with st.spinner(f"Analyzing on this Mac{wait_note}..."):
        try:
            result["assessment"] = assessment.assess(
                description, age=age, sex=sex or None, duration=duration or None, images=images,
                sources=result["sources"], deep_reasoning=deep_reasoning,
            )
        except assessment.AssessmentError as e:
            result["error"] = str(e)
        except Exception as e:
            result["error"] = f"Error communicating with Ollama: {e}"
    st.session_state["symptom_result"] = result

result = st.session_state.get("symptom_result")
if result:
    # Rule-based flags are shown first and regardless of what the model returned.
    for flag in result["flags"]:
        st.error(f"**🚨 {flag.name}** — {flag.action}  \nTriggered by: {', '.join(flag.matched)}")
    if result["notice"]:
        st.info(result["notice"])
    if result["error"]:
        st.error(result["error"])

    a = result["assessment"]
    if a and (claims := safety.check_output(a)):
        st.warning(safety.warning_for(claims), icon="⚠️")
    if a:
        for flag in a.red_flags:
            st.error(f"🚨 {flag}")
        st.subheader("Summary")
        st.write(a.summary)

        if a.possible_conditions:
            st.subheader("Possible conditions to consider")
            for c in a.possible_conditions:
                with st.expander(f"{LIKELIHOOD_BADGE[c.likelihood]} · {c.name}"):
                    if c.supporting_findings:
                        st.markdown("**Supporting:** " + "; ".join(c.supporting_findings))
                    if c.findings_against:
                        st.markdown("**Against:** " + "; ".join(c.findings_against))
                    if c.sources:
                        st.markdown("**Literature:** " + ", ".join(f"[{n}]" for n in c.sources))

        # --- Medicines to consider (on request, prescribers only) ------------
        if a.possible_conditions and can(current_role(), "suggest_medicines"):
            st.subheader("💊 Medicines to consider")
            meds = result.get("medicines")
            if meds is None:
                st.caption("Medicines commonly used for each possible condition, for you to consider if you confirm "
                           "it. Generic names, what each is for and what to check. No doses. About a minute.")
                if st.button("Suggest medicines for these conditions", key="suggest_medicines"):
                    with st.spinner("The local model is listing medicines..."):
                        try:
                            context = result["context"]
                            findings = assessment.build_findings(
                                result["presentation"], age=context["age"], sex=context["sex"] or None,
                                duration=context["duration"] or None)
                            result["medicines"] = medicines.suggest(findings, a.possible_conditions)
                            result["medicines_error"] = None
                        except medicines.MedicinesError as e:
                            result["medicines_error"] = str(e)
                        except Exception as e:
                            result["medicines_error"] = f"Error communicating with Ollama: {e}"
                    st.rerun()
                if result.get("medicines_error"):
                    st.error(result["medicines_error"])
            else:
                if result["flags"] or a.red_flags:
                    st.error("🚨 Emergency signs were found above: arrange emergency care first. These lists don't "
                             "replace emergency treatment.")
                st.warning(MEDICINES_NOTICE, icon="💊")
                if meds["doses_removed"]:
                    st.caption("The model included dose details; they were removed.")
                if claims := safety.check_output(meds):
                    st.warning(safety.warning_for(claims), icon="⚠️")
                if meds.get("allergies"):
                    st.error("⛔ Allergies stated in the findings: " + ", ".join(meds["allergies"]) +
                             ". Matching medicines are marked below.")
                if meds["general_cautions"]:
                    st.markdown("**Check for every option:** " + "; ".join(meds["general_cautions"]))
                for item in meds["conditions"]:
                    with st.expander(f"If {item['condition']} is confirmed ({LIKELIHOOD_BADGE[item['likelihood']]})",
                                     expanded=item["likelihood"] == "high"):
                        if item["note"]:
                            st.info(item["note"])
                        for med in item["medicines"]:
                            line = f"**{med['name']}** · {ROLE_LABEL[med['role']]}"
                            if med["purpose"]:
                                line += f" — {med['purpose']}"
                            if med.get("allergy"):
                                st.error(f"⛔ {line}  \n{med['allergy']} Don't use without checking the allergy "
                                         "history.")
                            else:
                                st.markdown(line)
                            if med.get("cross_reaction"):
                                st.caption(f"⚠️ {med['cross_reaction']}")
                            if med["cautions"]:
                                st.caption("Check: " + "; ".join(med["cautions"]))
                        if not item["medicines"] and not item["note"]:
                            st.caption("No medicines suggested.")

        for heading, items in (
            ("Visual findings", a.visual_findings),
            ("Questions to ask next", a.follow_up_questions),
            ("Suggested next steps", a.suggested_next_steps),
        ):
            if items:
                st.subheader(heading)
                st.markdown("\n".join(f"- {item}" for item in items))

    if result["sources"]:
        cited = {n for c in (a.possible_conditions if a else []) for n in c.sources}
        st.subheader("Literature from your library")
        for number, doc in enumerate(result["sources"], start=1):
            where = "Patent" if doc.kind == "patent" else (doc.venue or "Article")
            year = f", {doc.year}" if doc.year else ""
            mark = " · cited" if number in cited else ""
            st.markdown(f"**[{number}]** [{doc.title}]({doc.url}) — {where}{year}{mark}")
    elif a:
        st.caption("Add articles and patents on the Literature page to get answers backed by cited evidence.")

    # --- Save to a patient's record ----------------------------------------
    # Only doctors and nurses save assessments; the database layer enforces the same rule.
    if a and can(current_role(), "save_assessments"):
        try:
            patients = (db := get_session_db()).list_patients()
        except (KeystoreError, PatientDBError) as e:
            st.warning(f"Can't open patient records to save this assessment: {e}")
            patients = []
        if result["saved_to"]:
            st.success(f"Saved to {result['saved_to']}'s record.")
        elif patients:
            st.subheader("Save to a patient's record")
            by_id = {p["id"]: p for p in patients}
            chosen = st.selectbox("Patient", list(by_id), index=None, placeholder="Choose a patient",
                                  format_func=lambda i: patient_label(by_id[i]), key="save_patient")
            if st.button("Save assessment", disabled=chosen is None, key="save_assessment"):
                context = ", ".join(f"{k}: {v}" for k, v in result["context"].items() if v not in (None, ""))
                presentation = result["presentation"] + (f" ({context})" if context else "")
                db.save_assessment(chosen, presentation, {
                    "rule_flags": [f"{f.name}: {f.action}" for f in result["flags"]],
                    "assessment": a.model_dump(),
                    "medicines": result.get("medicines"),
                    "sources": [{"doc_id": d.doc_id, "title": d.title, "url": d.url} for d in result["sources"]],
                }, model=models.chat_model())
                result["saved_to"] = f"{by_id[chosen]['first_name']} {by_id[chosen]['last_name']}"
                st.rerun()
