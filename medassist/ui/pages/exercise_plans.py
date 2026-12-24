"""Home exercise plans: draft one with the local model or from the library, edit it, approve it
(which schedules the reviews as follow-ups), and print the patient's chart."""

from datetime import date, timedelta

import ollama
import streamlit as st

from medassist.auth.roles import can
from medassist.core import red_flags
from medassist.rehab import library
from medassist.rehab import plan as rehab_plan
from medassist.rehab.chart import render_chart
from medassist.ui.common import DECISION_SUPPORT, current_role, footer_note, get_session_db, patient_label, stop

st.title("🏃 Exercise Plans")
footer_note(DECISION_SUPPORT + " Drafts come from the local model on this Mac. Nothing is saved or printed "
            "until you approve the plan.")

db = get_session_db()
role = current_role()
user = st.session_state["user"]
can_edit, can_print = can(role, "edit_records"), can(role, "print_exercise_charts")

patients = db.list_patients()
if not patients:
    st.info("No patients yet. Add or import patients on the Patients page.")
    stop()

by_id = {p["id"]: p for p in patients}
if st.session_state.get("plan_patient") not in by_id:
    chosen = st.session_state.get("patient_choice")  # the patient open on the Patients page
    st.session_state["plan_patient"] = chosen if chosen in by_id else None
patient_id = st.selectbox("Patient", list(by_id), format_func=lambda i: patient_label(by_id[i]),
                          placeholder="Choose a patient", key="plan_patient")
if patient_id is None:
    stop()
patient = db.get_patient(patient_id)
viewed = st.session_state.setdefault("plan_viewed", set())
if patient_id not in viewed:
    db.record_view(patient_id, "opened exercise plans")
    viewed.add(patient_id)

drafts = st.session_state.setdefault("plan_drafts", {})
REGIONS = list(dict.fromkeys(e.region for e in library.EXERCISES))
LIBRARY_CHOICES = [e.id for region in REGIONS for e in library.EXERCISES if e.region == region]


def library_label(library_id):
    return f"{library.BY_ID[library_id].region} · {library.BY_ID[library_id].name}" if library_id else \
        "No built-in picture"


def start_draft(plan, replaces=None, flags=(), warning=None):
    """Put a plan in the editor; every exercise gets an id for its widgets."""
    previous = drafts.get(patient_id, {})
    state = {"plan": plan, "replaces": replaces, "flags": list(flags), "warning": warning, "photos": {},
             "rev": previous.get("rev", 0) + 1, "next_uid": 0}
    for ex in plan["exercises"]:
        ex["_uid"] = state["next_uid"] = state["next_uid"] + 1
    drafts[patient_id] = state


def add_exercise(state, exercise):
    state["next_uid"] += 1
    exercise["_uid"] = state["next_uid"]
    state["plan"]["exercises"].append(exercise)


def lines(text):
    return [line.strip(" -•\t") for line in (text or "").splitlines() if line.strip(" -•\t")]


def photos_for(plan):
    """The clinician's own photos used by a saved plan, by attachment id."""
    found = {}
    for ex in plan["exercises"]:
        if ex.get("photo_id"):
            row = db.get_attachment(ex["photo_id"])
            if row:
                found[ex["photo_id"]] = row["data"]
    return found


def follow_up_status(note_ids):
    """(date, status) for each of a plan's review notes: due, done or cancelled."""
    notes = db.notes(patient_id, kinds=["Follow-up"])
    latest = {}
    for note in notes:
        for version in [note] + note["history"]:
            latest[version["id"]] = note
    shown = []
    for note_id in note_ids:
        note = latest.get(note_id)
        if note is None:
            continue
        first = (note["history"][-1] if note["history"] else note)["follow_up"]
        if note["follow_up"]:
            shown.append((note["follow_up"], "due"))
        else:
            shown.append((first, "cancelled" if "Cancelled:" in note["body"] else "done"))
    return shown


# --- Saved plans ----------------------------------------------------------------
just_saved = st.session_state.pop("plan_just_saved", None)
if just_saved:
    st.success("Plan approved and saved. Its reviews are on the Follow-ups page. Download the chart for the "
               "patient below.")
saved_plans = db.exercise_plans(patient_id)
if saved_plans:
    st.subheader("Current plans")
for row in saved_plans:
    plan = row["plan"]
    label = (f"From {plan['start_date']} · {len(plan['exercises'])} exercises · {plan['weeks']} weeks · "
             f"approved by {row['created_by']}" + (f" · revision {len(row['history']) + 1}" if row["history"] else ""))
    with st.expander(label, expanded=row["id"] == just_saved or len(saved_plans) == 1):
        if plan["goals"]:
            st.markdown("**Goals:** " + "; ".join(plan["goals"]))
        photos = photos_for(plan)
        for n, ex in enumerate(plan["exercises"], 1):
            pic, text = st.columns([2, 5])
            if ex.get("photo_id") in photos:
                pic.image(photos[ex["photo_id"]], use_container_width=True)
            elif ex.get("library_id") in library.BY_ID:
                pic.image(library.picture(ex["library_id"]), use_container_width=True)
            text.markdown(f"**{n}. {ex['name']}** — {rehab_plan.dose(ex)}  \n*What it's for:* {ex['purpose']}")
        reviews = follow_up_status(row["follow_ups"])
        if reviews:
            st.markdown("**Reviews:** " + ", ".join(f"{d} ({status})" for d, status in reviews))
        c1, c2 = st.columns(2)
        if can_print:
            prepared = plan.get("approved_by") or {"name": row["created_by"], "role": row["author_role"]}
            c1.download_button(
                "Download the patient's chart (PDF)", lambda plan=plan, photos=photos, prepared=prepared:
                render_chart(patient, plan, prepared, photos),
                file_name=f"exercise-plan-{patient_id}-{row['id']}.pdf", mime="application/pdf",
                key=f"chart_{row['id']}", type="primary", on_click=db.record_chart_print, args=(patient_id, row["id"]))
        if can_edit and c2.button("Revise this plan", key=f"revise_{row['id']}",
                                  help="Opens a copy to edit. Approving it replaces this plan and cancels its "
                                       "open reviews."):
            copy = {**plan, "exercises": [dict(ex) for ex in plan["exercises"]]}
            copy["start_date"] = date.today().isoformat()
            copy["review_dates"] = rehab_plan.review_dates(copy["start_date"],
                                                           rehab_plan.default_review_weeks(copy["weeks"]))
            start_draft(copy, replaces=row["id"])
            st.rerun()

if not can_edit:
    stop()

# --- Asking for a draft ---------------------------------------------------------
state = drafts.get(patient_id)
if state is None:
    st.subheader("New plan")
    latest = db.notes(patient_id, kinds=["Assessment"])
    prefill = f"{latest[0]['title']}\n{latest[0]['body']}"[:1500] if latest else ""
    with st.form("plan_request"):
        findings = st.text_area("Findings and problem", prefill, height=140, key="plan_findings",
                                help="Your assessment: the problem, what you found and anything to avoid. Filled in "
                                     "from the latest Assessment note, if there is one.")
        goals = st.text_area("Goals (optional)", key="plan_goals", height=70,
                             placeholder="e.g. climb stairs without pain; return to gardening")
        c1, c2, c3 = st.columns([3, 2, 2])
        equipment = c1.multiselect("Equipment the patient has", rehab_plan.EQUIPMENT, key="plan_equipment",
                                   help="A chair, a wall and the floor are always assumed.")
        weeks = c2.select_slider("Plan length", rehab_plan.PLAN_WEEKS, value=6, key="plan_weeks",
                                 format_func=lambda w: f"{w} weeks")
        deep = c3.toggle("Deeper reasoning", key="plan_think", help="Slower (a few minutes) but more thorough.")
        b1, b2 = st.columns(2)
        ask_model = b1.form_submit_button("Draft a plan with the local model", type="primary")
        by_hand = b2.form_submit_button("Build it myself from the library")
    if by_hand:
        start_draft(rehab_plan.empty_plan(weeks))
        st.rerun()
    if ask_model:
        flags = red_flags.screen(findings)
        conditions = db.records("conditions", patient_id)
        since = (date.today() - timedelta(days=90)).isoformat()
        symptoms = [s for s in db.records("symptoms", patient_id) if s["recorded_at"][:10] >= since]
        context = rehab_plan.patient_context(patient, conditions, symptoms)
        with st.spinner("The local model is drafting a plan..."):
            try:
                draft = rehab_plan.draft_plan(findings, goals, equipment, weeks, context, think=deep)
            except rehab_plan.PlanError as e:
                st.warning(f"The model couldn't draft a plan ({e}). Try again, or build it yourself from the library.")
                draft = None
            except (ollama.ResponseError, ConnectionError, OSError) as e:
                st.warning(f"The local model isn't available ({e}). You can build the plan yourself from the library.")
                draft = None
        if draft is not None:
            start_draft(draft, flags=flags, warning=rehab_plan.warnings(draft))
            st.rerun()
        for flag in flags:
            st.error(f"🚩 {flag.name}. {flag.action}")
    stop()

# --- Editing the draft ----------------------------------------------------------
plan = state["plan"]
k = f"pd{patient_id}_r{state['rev']}_"
st.subheader("Revising the plan" if state["replaces"] else "Draft plan")
st.caption("Check and edit everything below. Pictures come from the built-in library or your own photo; the "
           "printed chart shows each exercise with its picture and what it's for.")
for flag in state["flags"]:
    st.error(f"🚩 Check before prescribing exercise: {flag.name}. {flag.action}")
if plan["clinician_notes"]:
    st.info("**For you to check (from the model)**\n" + "\n".join(f"- {n}" for n in plan["clinician_notes"]))
if state["warning"]:
    st.warning(state["warning"])

plan["goals"] = lines(st.text_area("Goals (one per line)", "\n".join(plan["goals"]), key=k + "goals", height=80))

remove = None
for n, ex in enumerate(plan["exercises"], 1):
    w = f"{k}{ex['_uid']}_"
    with st.container(border=True):
        left, right = st.columns([2, 3])
        with left:
            choices = [""] + LIBRARY_CHOICES
            current = ex["library_id"] if ex["library_id"] in library.BY_ID else ""
            ex["library_id"] = st.selectbox("Picture", choices, index=choices.index(current), key=w + "lib",
                                            format_func=library_label)
            upload = st.file_uploader("Or your own photo", type=["png", "jpg", "jpeg"], key=w + "photo",
                                      help="For example of the patient doing the exercise. Kept in the encrypted "
                                           "patient database.")
            if upload is not None:
                state["photos"][ex["_uid"]] = (upload.name, upload.type or "image/jpeg", upload.getvalue())
            own = state["photos"].get(ex["_uid"])
            if own:
                st.image(own[2], use_container_width=True)
            elif ex.get("photo_id") and db.get_attachment(ex["photo_id"]):
                st.image(db.get_attachment(ex["photo_id"])["data"], use_container_width=True)
                if st.button("Use the drawing instead", key=w + "drop_photo"):
                    ex["photo_id"] = None
                    st.rerun()
            elif ex["library_id"]:
                st.image(library.picture(ex["library_id"]), use_container_width=True)
            else:
                st.caption("No picture: the chart will say you'll show the patient this exercise.")
            lib = library.BY_ID.get(ex["library_id"])
            if lib and lib.name != ex["name"] and st.button(
                    "Use this exercise's wording", key=w + "fill",
                    help="Replaces the name, what it's for, steps, cautions and dose with the library's."):
                filled = {**rehab_plan.from_library(lib.id), "progression": ex["progression"]}
                plan["exercises"][n - 1] = filled
                filled["_uid"] = state["next_uid"] = state["next_uid"] + 1
                st.rerun()
        with right:
            ex["name"] = st.text_input(f"Exercise {n}", ex["name"], key=w + "name").strip()
            ex["purpose"] = st.text_area("What it's for (in plain words, for the patient)", ex["purpose"],
                                         key=w + "purpose", height=80).strip()
            ex["instructions"] = lines(st.text_area("How to do it (one step per line)", "\n".join(ex["instructions"]),
                                                    key=w + "steps", height=110))
            c = st.columns([1, 1, 1, 2])
            ex["sets"] = int(c[0].number_input("Sets", 1, 10, max(1, min(10, ex["sets"])), key=w + "sets"))
            ex["reps"] = int(c[1].number_input("Reps", 0, 50, max(0, min(50, ex["reps"])), key=w + "reps",
                                               help="0 for a held position or a timed activity."))
            ex["hold_seconds"] = int(c[2].number_input("Hold (s)", 0, 300, max(0, min(300, ex["hold_seconds"])),
                                                       key=w + "hold"))
            ex["frequency"] = c[3].text_input("How often", ex["frequency"], key=w + "freq",
                                              help="e.g. Once a day; 3 times a week; Daily, 10 minutes").strip()
            ex["progression"] = st.text_input("Making it harder", ex["progression"], key=w + "prog").strip()
            ex["cautions"] = lines(st.text_area("Take care (one per line)", "\n".join(ex["cautions"]),
                                                key=w + "cautions", height=70))
            st.caption(f"Chart reads: {rehab_plan.dose(ex) or '—'}")
            if st.button("Remove this exercise", key=w + "remove"):
                remove = n - 1
if remove is not None:
    plan["exercises"].pop(remove)
    st.rerun()

a1, a2, a3 = st.columns([3, 1, 2])
pick = a1.selectbox("Add an exercise from the library", LIBRARY_CHOICES, format_func=library_label, index=None,
                    placeholder="Choose an exercise", key=k + "pick")
if a2.button("Add", key=k + "add", disabled=pick is None):
    add_exercise(state, rehab_plan.from_library(pick))
    st.rerun()
if a3.button("Add your own exercise", key=k + "add_own", help="One that isn't in the library."):
    add_exercise(state, rehab_plan.blank_exercise())
    st.rerun()

plan["stop_signs"] = lines(st.text_area("Stop and get help if (one per line)", "\n".join(plan["stop_signs"]),
                                        key=k + "stop", height=100))

st.markdown("**Schedule**")
s1, s2, s3 = st.columns([2, 2, 3])
start = s1.date_input("Start date", date.fromisoformat(plan["start_date"]), key=k + "start")
plan["weeks"] = s2.select_slider("Plan length", rehab_plan.PLAN_WEEKS, value=plan["weeks"], key=k + "weeks",
                                 format_func=lambda wk: f"{wk} weeks")
old_start = date.fromisoformat(plan["start_date"])
current_weeks = [round((date.fromisoformat(d) - old_start).days / 7) for d in plan["review_dates"]]
options = list(range(1, plan["weeks"] + 1))
review_weeks = s3.multiselect("Reviews (weeks from the start)", options,
                              default=[wk for wk in current_weeks if wk in options], key=k + "reviews",
                              help="Each review becomes a follow-up on the patient's record and the Follow-ups page.")
plan["start_date"] = start.isoformat()
plan["review_dates"] = rehab_plan.review_dates(start, review_weeks)
st.caption("Reviews on " + (", ".join(plan["review_dates"]) or "no dates: no follow-ups will be scheduled"))

issues = rehab_plan.problems(plan)
for issue in issues:
    st.caption(f"⚠️ {issue}")
b1, b2 = st.columns([3, 1])
if b1.button("Approve and save the plan", type="primary", key=k + "approve", disabled=bool(issues),
             help="Saves the plan to the patient's record, schedules the reviews and makes the chart available."):
    final = {**plan, "exercises": [], "approved_by": {"name": user["display_name"], "role": role}}
    for ex in plan["exercises"]:
        clean = {key: value for key, value in ex.items() if key != "_uid"}
        own = state["photos"].get(ex["_uid"])
        if own:
            clean["photo_id"] = db.add_attachment(patient_id, f"exercise photo: {own[0]}", own[1], own[2])
        final["exercises"].append(rehab_plan.normalise_exercise(clean))
    st.session_state["plan_just_saved"] = db.save_exercise_plan(patient_id, final, replaces=state["replaces"])
    del drafts[patient_id]
    st.rerun()
if b2.button("Discard", key=k + "discard"):
    del drafts[patient_id]
    st.rerun()
