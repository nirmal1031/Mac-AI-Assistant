"""Exercise plans: the picture library, the model's draft, saving and revising, follow-ups, and
the patient's chart. The model is faked; no Ollama is needed."""

import io
import json
from datetime import date, timedelta
from unittest.mock import patch

import pytest
from PIL import Image

from medassist import config
from medassist.auth.roles import PermissionDenied
from medassist.core import llm
from medassist.patients import keystore
from medassist.patients.db import PatientDB, PatientDBError
from medassist.rehab import chart, library
from medassist.rehab import plan as rehab_plan
from medassist.rehab.figures import Figure, Pose, render_png


def database():
    return PatientDB(config.PATIENTS_PATH, keystore.get_or_create_key())


def patient(db, synthetic=True):
    return db.add_patient("Jane", "Testperson", "1968-04-02", "Female", is_synthetic=synthetic)


def approved_plan(exercises=("quad_set", "sit_to_stand"), review_weeks=(2, 4), start=None):
    plan = rehab_plan.empty_plan(6, start=start)
    plan["goals"] = ["Climb stairs without pain"]
    plan["exercises"] = [rehab_plan.from_library(e) for e in exercises]
    plan["review_dates"] = rehab_plan.review_dates(plan["start_date"], review_weeks)
    return plan


def model_reply(**overrides):
    reply = {
        "goals": ["Walk to the shops without knee pain"],
        "exercises": [
            {"name": "Static quads", "library_id": "quad_set", "purpose": "Wakes up the thigh muscle that steadies "
             "your knee.", "instructions": [], "sets": 3, "reps": 10, "hold_seconds": 5, "frequency": "3 times a day",
             "progression": "Add a second set after a week.", "cautions": ["Stop if the knee swells."]},
            {"name": "Mini squat", "library_id": "squat_99", "purpose": "Builds thigh strength for stairs.",
             "instructions": ["Hold a chair.", "Bend your knees a little."], "sets": 99, "reps": 500,
             "hold_seconds": -3, "frequency": "Once a day", "progression": "", "cautions": []},
            {"name": "Stationary cycling", "library_id": "", "purpose": "Gets the knee moving without jarring it.",
             "instructions": ["Pedal gently with no resistance."], "sets": 1, "reps": 0, "hold_seconds": 0,
             "frequency": "Daily, 10 minutes", "progression": "Add 2 minutes a week.", "cautions": []},
        ],
        "stop_signs": ["New numbness in the leg."],
        "review_weeks": [2, 4, 30],
        "clinician_notes": ["Check for knee effusion before progressing."],
    }
    reply.update(overrides)
    return {"message": {"content": json.dumps(reply)}, "done_reason": "stop"}


# --- The picture library ----------------------------------------------------------
def test_every_library_exercise_is_complete_and_has_a_picture():
    assert len(library.EXERCISES) >= 40
    assert len(library.BY_ID) == len(library.EXERCISES)  # ids are unique
    for e in library.EXERCISES:
        assert e.name and e.region and e.frequency, e.id
        assert e.purpose.endswith("."), e.id
        assert len(e.steps) >= 2 and e.cautions, e.id
        assert e.reps or e.hold_seconds, e.id
        image = Image.open(io.BytesIO(library.picture(e.id)))
        panels = 1 if e.figure.end is None else 2
        assert image.size == (330 * panels, 250), e.id
        # Not blank: a drawing has plenty of non-white pixels.
        assert sum(image.convert("L").histogram()[:200]) > 500, e.id


def test_print_pictures_are_twice_the_size():
    assert Image.open(io.BytesIO(library.picture("bridge", 2))).size == (1320, 500)


def test_every_region_a_physiotherapist_needs_is_covered():
    regions = {e.region for e in library.EXERCISES}
    assert {"Knee", "Hip", "Lower back", "Neck and upper back", "Shoulder", "Ankle and foot"} <= regions


def test_names_and_aliases_lead_back_to_their_own_exercise():
    for e in library.EXERCISES:
        for name in (e.name, *e.aliases):
            assert rehab_plan.match_library("", name) == e.id, (name, e.id)


@pytest.mark.parametrize("library_id, name, expected", [
    ("bridge", "anything", "bridge"),
    ("not_an_id", "Bridging", "bridge"),
    ("", "GLUTE BRIDGE!", "bridge"),
    ("", "Clamshell", ""),                       # not in the library: no picture, physio's photo instead
    ("", "Sit to stand (from a chair)", "sit_to_stand"),
    ("", "", ""),
])
def test_match_library(library_id, name, expected):
    assert rehab_plan.match_library(library_id, name) == expected


def test_held_position_is_drawn_as_one_panel():
    one = Image.open(io.BytesIO(render_png(Figure(Pose()))))
    two = Image.open(io.BytesIO(render_png(Figure(Pose(), Pose(arm_r=(80, 80)), moves=("hand_r",)))))
    assert one.width * 2 == two.width


# --- Checking and wording ---------------------------------------------------------
def test_library_exercises_keep_the_reviewed_steps_that_match_the_picture():
    ex = rehab_plan.normalise_exercise({"name": "Static quads", "library_id": "quad_set", "purpose": "For your knee.",
                                        "instructions": [], "cautions": ["Stop if it swells."]})
    assert ex["instructions"] == list(library.BY_ID["quad_set"].steps)
    assert ex["purpose"] == "For your knee."  # the patient-specific line is kept
    assert ex["cautions"][0] == library.BY_ID["quad_set"].cautions[0] and "Stop if it swells." in ex["cautions"]


def test_doses_are_kept_within_limits():
    ex = rehab_plan.normalise_exercise({"name": "Mystery", "sets": 99, "reps": 500, "hold_seconds": -3,
                                        "purpose": "x", "instructions": ["y"]})
    assert (ex["sets"], ex["reps"], ex["hold_seconds"]) == (10, 50, 0)
    ex = rehab_plan.normalise_exercise({"name": "Bridging", "sets": "three", "reps": 0, "hold_seconds": 0})
    assert ex["sets"] == 1 and (ex["reps"], ex["hold_seconds"]) == (10, 5)  # library default dose


@pytest.mark.parametrize("ex, text", [
    ({"sets": 3, "reps": 10, "hold_seconds": 0, "frequency": "Once a day"}, "3 sets of 10. Once a day."),
    ({"sets": 1, "reps": 8, "hold_seconds": 5, "frequency": "twice a day."},
     "1 set of 8, hold each for 5 seconds. Twice a day."),
    ({"sets": 3, "reps": 0, "hold_seconds": 30, "frequency": "Once a day"}, "Hold for 30 seconds, 3 times. Once a day."),
    ({"sets": 1, "reps": 0, "hold_seconds": 0, "frequency": "Daily, 10 minutes"}, "Daily, 10 minutes."),
    ({"sets": 2, "reps": 10, "hold_seconds": 0, "frequency": ""}, "2 sets of 10."),
])
def test_dose_reads_naturally(ex, text):
    assert rehab_plan.dose(ex) == text


def test_problems_block_approval_until_the_plan_is_complete():
    plan = rehab_plan.empty_plan()
    assert "Add at least one exercise." in rehab_plan.problems(plan)
    plan["exercises"] = [{**rehab_plan.blank_exercise(), "name": "Walking"}]
    found = rehab_plan.problems(plan)
    assert "Walking: say what it's for." in found and "Walking: add the steps." in found
    plan["exercises"] = [rehab_plan.from_library("bridge")]
    plan["stop_signs"] = []
    assert rehab_plan.problems(plan) == ["Add when to stop and get help."]


def test_diagnostic_wording_in_a_plan_is_flagged():
    plan = approved_plan()
    assert rehab_plan.warnings(plan) is None
    plan["exercises"][0]["purpose"] = "You have patellofemoral pain syndrome, so this strengthens the thigh."
    assert "diagnosis" in rehab_plan.warnings(plan)


# --- The model's draft ------------------------------------------------------------
def test_draft_plan_sends_findings_and_catalogue_but_no_identifiers():
    db = database()
    pid = patient(db)
    db.add_condition(pid, "Osteoarthritis of knee", "2020-01-01")
    context = rehab_plan.patient_context(db.get_patient(pid), db.records("conditions", pid), [])
    with patch("ollama.chat", return_value=model_reply()) as chat:
        plan = rehab_plan.draft_plan("Right knee pain on stairs, quads weak", "Stairs", ["resistance band"], 6,
                                     context, start=date(2027, 1, 4))
    sent = chat.call_args.kwargs
    message = sent["messages"][1]["content"]
    assert "Right knee pain on stairs" in message and "Osteoarthritis of knee" in message
    assert "Female, 58 years" in message or "Female" in message
    assert "Jane" not in message and "Testperson" not in message and "1968" not in message
    assert "quad_set | Static quads" in message  # the catalogue
    assert "chair, floor, resistance band, wall" in message
    assert sent["think"] is False and sent["format"]["title"] == "DraftPlan"

    names = [e["name"] for e in plan["exercises"]]
    assert names == ["Static quads", "Mini squat", "Stationary cycling"]
    assert plan["exercises"][1]["library_id"] == "mini_squat"   # a bad id matched by name
    assert plan["exercises"][1]["sets"] == 10                   # clamped
    assert plan["exercises"][2]["library_id"] == ""             # any exercise allowed, without a picture
    assert plan["review_dates"] == ["2027-01-18", "2027-02-01"]  # week 30 is outside a 6-week plan
    assert plan["clinician_notes"] and plan["model"] == config.MODEL


def test_draft_plan_falls_back_to_default_stop_signs_and_reviews():
    with patch("ollama.chat", return_value=model_reply(stop_signs=[], review_weeks=[])):
        plan = rehab_plan.draft_plan("Low back pain", "", [], 4, "Patient: Male, 40 years.")
    assert plan["stop_signs"] == rehab_plan.DEFAULT_STOP_SIGNS
    assert len(plan["review_dates"]) == 2  # weeks 2 and 4


def test_draft_plan_errors_are_plan_errors():
    with patch("ollama.chat", return_value={"message": {"content": "not json"}}):
        with pytest.raises(rehab_plan.PlanError):
            rehab_plan.draft_plan("x", "", [], 6, "")
    with patch("medassist.core.llm.call_model", side_effect=llm.ModelError("too long")):
        with pytest.raises(rehab_plan.PlanError, match="too long"):
            rehab_plan.draft_plan("x", "", [], 6, "")


def test_deeper_reasoning_is_passed_to_the_model():
    with patch("ollama.chat", return_value=model_reply()) as chat:
        rehab_plan.draft_plan("x", "", [], 6, "", think=True)
    assert chat.call_args.kwargs["think"] is True


# --- Saving, revising and follow-ups ------------------------------------------------
def test_approving_a_plan_saves_it_with_a_note_and_one_follow_up_per_review():
    db = database().as_user("physio", "allied")
    pid = patient(db)
    plan_id = db.save_exercise_plan(pid, approved_plan())
    [saved] = db.exercise_plans(pid)
    assert saved["id"] == plan_id and saved["plan"]["exercises"][0]["library_id"] == "quad_set"
    notes = db.notes(pid)
    [plan_note] = [n for n in notes if n["kind"] == "Treatment / exercise plan"]
    assert "Static quads" in plan_note["body"] and plan_note["follow_up"] is None
    reviews = sorted((n for n in notes if n["kind"] == "Follow-up"), key=lambda n: n["follow_up"])
    assert [n["title"] for n in reviews] == ["Exercise plan review 1 of 2", "Exercise plan review 2 of 2"]
    assert [n["follow_up"] for n in reviews] == approved_plan()["review_dates"]
    actions = [(a["action"], a["entity"]) for a in db.audit_log(pid)]
    assert ("create", "exercise_plan") in actions and actions.count(("create", "clinical_note")) == 3
    assert all(a["user"] == "physio" for a in db.audit_log(pid) if a["entity"] in ("exercise_plan", "clinical_note"))


def test_an_incomplete_plan_is_refused_by_the_database():
    db = database().as_user("physio", "allied")
    pid = patient(db)
    plan = approved_plan()
    plan["exercises"][0]["purpose"] = ""
    with pytest.raises(PatientDBError, match="say what it's for"):
        db.save_exercise_plan(pid, plan)
    assert db.exercise_plans(pid) == [] and db.notes(pid) == []  # nothing half-saved


def test_only_clinicians_make_plans_and_print_charts():
    db = database()
    pid = patient(db)
    admin = db.as_user("admin", "admin")
    with pytest.raises(PermissionDenied):
        admin.save_exercise_plan(pid, approved_plan())
    with pytest.raises(PermissionDenied):
        admin.record_chart_print(pid, 1)
    for role in ("doctor", "nurse", "allied"):
        db.as_user(role, role).save_exercise_plan(pid, approved_plan())


def test_revising_a_plan_cancels_its_open_reviews_but_keeps_the_done_ones():
    db = database().as_user("physio", "allied")
    pid = patient(db)
    first = db.save_exercise_plan(pid, approved_plan(review_weeks=(2, 4, 6)))
    reviews = sorted((n for n in db.notes(pid) if n["kind"] == "Follow-up"), key=lambda n: n["follow_up"])
    db.complete_follow_up(reviews[0]["id"], "Doing them most days.")
    db.reschedule_follow_up(reviews[1]["id"], date.today() + timedelta(days=40))

    second = db.save_exercise_plan(pid, approved_plan(exercises=("bridge",), review_weeks=(3,)), replaces=first)
    [current] = db.exercise_plans(pid)
    assert current["id"] == second and [h["id"] for h in current["history"]] == [first]
    open_reviews = db.follow_ups(date.today() + timedelta(days=365), created_by="physio")
    assert [r["title"] for r in open_reviews] == ["Exercise plan review 1 of 1"]  # only the new plan's
    bodies = [n["body"] for n in db.notes(pid, kinds=["Follow-up"])]
    assert sum("Cancelled: the exercise plan was revised." in b for b in bodies) == 2  # incl. the rescheduled one
    assert any("Doing them most days." in b for b in bodies)
    with pytest.raises(PatientDBError, match="already been revised"):
        db.save_exercise_plan(pid, approved_plan(), replaces=first)


def test_a_plan_from_another_patient_cant_be_revised():
    db = database().as_user("physio", "allied")
    a, b = patient(db), db.add_patient("John", "Other", "1970-01-01", "Male", is_synthetic=True)
    plan_id = db.save_exercise_plan(a, approved_plan())
    with pytest.raises(PatientDBError, match="isn't on this patient's record"):
        db.save_exercise_plan(b, approved_plan(), replaces=plan_id)


def test_follow_ups_lists_open_ones_due_by_a_date():
    db = database()
    pid = patient(db)
    physio, nurse = db.as_user("physio", "allied"), db.as_user("nurse1", "nurse")
    today = date.today()
    physio.add_note(pid, "Follow-up", "Overdue check", "Body", today - timedelta(days=3))
    physio.add_note(pid, "Follow-up", "Later check", "Body", today + timedelta(days=60))
    nurse.add_note(pid, "Progress note", "Nurse review", "Body", today)
    mine = physio.follow_ups(today, created_by="physio")
    assert [r["title"] for r in mine] == ["Overdue check"]
    assert mine[0]["first_name"] == "Jane"
    everyone = physio.follow_ups(today + timedelta(days=90))
    assert [r["title"] for r in everyone] == ["Overdue check", "Nurse review", "Later check"]

    physio.complete_follow_up(mine[0]["id"], "Seen.")
    assert physio.follow_ups(today, created_by="physio") == []
    with pytest.raises(PatientDBError, match="already been done"):
        physio.complete_follow_up(mine[0]["id"])
    with pytest.raises(PermissionDenied):
        db.as_user("admin", "admin").follow_ups(today)


def test_chart_downloads_and_exports_include_plans():
    db = database().as_user("doc", "doctor")
    pid = patient(db)
    plan_id = db.save_exercise_plan(pid, approved_plan())
    db.record_chart_print(pid, plan_id)
    [entry] = [a for a in db.audit_log(pid) if a["action"] == "export"]
    assert entry["entity"] == "exercise_plan" and entry["detail"] == "exercise chart downloaded as PDF"
    export = db.export_patient(pid)
    assert export["exercise_plans"][0]["plan"]["exercises"][0]["name"] == "Static quads (thigh tightening)"


def test_deleting_a_patient_deletes_their_plans():
    db = database().as_user("doc", "doctor")
    pid = patient(db)
    db.save_exercise_plan(pid, approved_plan())
    db.delete_patient(pid)
    assert db._rows("SELECT * FROM exercise_plans") == []


# --- The chart --------------------------------------------------------------------
def chart_text(pdf_bytes):
    from pypdf import PdfReader
    return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf_bytes)).pages)


PATIENT = {"first_name": "Jane", "last_name": "Testperson", "birth_date": "1968-04-02", "sex": "Female",
           "is_synthetic": 1}
PHYSIO = {"name": "Alex Physio", "role": "allied"}


def test_chart_shows_each_exercise_with_what_it_is_for_and_a_tick_chart():
    pytest.importorskip("pypdf")
    plan = approved_plan(exercises=("quad_set", "bridge", "calf_stretch"))
    plan["exercises"].append(rehab_plan.normalise_exercise({
        "name": "Stationary cycling", "purpose": "Gets the knee moving.", "instructions": ["Pedal gently."],
        "sets": 1, "reps": 0, "hold_seconds": 0, "frequency": "Daily, 10 minutes"}))
    pdf = chart.render_chart(PATIENT, plan, PHYSIO)
    text = " ".join(chart_text(pdf).split())
    assert "Your exercise plan" in text and "Jane Testperson" in text and "SYNTHETIC TEST DATA" in text
    for ex in plan["exercises"]:
        assert ex["name"] in text
    assert text.count("What it's for") == 4 and "Gets the knee moving." in text
    assert "Hold for 30 seconds, 3 times. 2 times a day." in text  # the calf stretch's dose
    assert "Your clinician will show you this exercise." in text   # no picture for cycling
    assert "Weekly tick chart" in text and "Mon" in text
    assert "Prepared by Alex Physio (Allied health worker)" in text
    assert "Stop and contact your clinician" in text
    assert b"/Subtype /Image" in pdf  # the drawings are embedded


def test_chart_uses_the_clinicians_photo_and_skips_unreadable_files():
    pytest.importorskip("pypdf")
    photo = io.BytesIO()
    Image.new("RGB", (400, 300), (200, 120, 90)).save(photo, format="JPEG")
    plan = approved_plan(exercises=("bridge", "quad_set"))
    plan["exercises"][0]["photo_id"] = 7
    plan["exercises"][1]["photo_id"] = 8
    pdf = chart.render_chart(PATIENT, plan, PHYSIO, photos={7: photo.getvalue(), 8: b"not an image"})
    assert pdf.count(b"/Subtype /Image") == 2  # the photo, and the drawing for the unreadable one
    assert chart.photo_png(b"not an image") is None


def test_chart_prints_with_the_core_fonts_when_arial_is_missing(monkeypatch, tmp_path):
    pytest.importorskip("pypdf")
    from medassist.reports import pdf as report_pdf
    monkeypatch.setattr(report_pdf, "UNICODE_FONT", tmp_path / "missing.ttf")
    plan = approved_plan(exercises=("cat_camel",))
    plan["goals"] = ["Bend down to tie shoes – without pain"]
    text = chart_text(chart.render_chart(PATIENT, plan, PHYSIO))
    assert "Cat-camel" in text and "tie shoes - without pain" in text
