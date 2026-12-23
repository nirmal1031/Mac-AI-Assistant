import hashlib

import streamlit as st

from medassist.core import assessment, red_flags
from medassist.voice import transcribe

LIKELIHOOD_BADGE = {"high": "🔴 High", "moderate": "🟠 Moderate", "low": "🟢 Low"}

st.title("🩺 Symptom Check")
st.warning(
    "Decision support only, not a diagnosis. Every suggestion must be confirmed by a "
    "qualified clinician. Use synthetic or de-identified data during development.",
    icon="⚠️",
)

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
    audio_bytes = recording.getvalue()
    digest = hashlib.sha256(audio_bytes).hexdigest()
    if digest not in st.session_state["transcribed_audio"]:
        with st.spinner("Transcribing..."):
            try:
                text = transcribe.transcribe(audio_bytes)
            except transcribe.TranscriptionUnavailable as e:
                st.error(str(e))
            except Exception as e:
                st.error(f"Could not transcribe the recording: {e}")
            else:
                st.session_state["transcribed_audio"].add(digest)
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
    result = {"flags": red_flags.screen(description), "assessment": None, "error": None, "notice": None}

    images = [u.getvalue() for u in uploads or []]
    if images and not assessment.supports_vision():
        result["notice"] = "The local model can't read images, so the images were not analyzed."
        images = []

    wait_note = " (deeper reasoning: this takes a few minutes)" if deep_reasoning else ""
    with st.spinner(f"Analyzing on this Mac{wait_note}..."):
        try:
            result["assessment"] = assessment.assess(
                description, age=age, sex=sex or None, duration=duration or None, images=images,
                deep_reasoning=deep_reasoning,
            )
        except assessment.AssessmentError as e:
            result["error"] = f"{e}. Please try again."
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

        for heading, items in (
            ("Visual findings", a.visual_findings),
            ("Questions to ask next", a.follow_up_questions),
            ("Suggested next steps", a.suggested_next_steps),
        ):
            if items:
                st.subheader(heading)
                st.markdown("\n".join(f"- {item}" for item in items))
