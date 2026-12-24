"""UI tests for the Exercise Plans and Follow-ups pages, signed in, with the local model faked."""

from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from medassist import config
from medassist.patients import keystore
from medassist.patients.db import PatientDB
from tests.fakes import sign_in
from tests.test_exercise_plans import approved_plan, model_reply

APP = str(Path(__file__).resolve().parents[1] / "app.py")
PLANS = "medassist/ui/pages/exercise_plans.py"
FOLLOW_UPS = "medassist/ui/pages/follow_ups.py"
DASHBOARD = "medassist/ui/pages/dashboard.py"


def database():
    return PatientDB(config.PATIENTS_PATH, keystore.get_or_create_key())


def seed():
    return database().add_patient("Jane", "Testperson", "1968-04-02", "Female", is_synthetic=True)


def open_page(page, role="allied"):
    app = AppTest.from_file(APP, default_timeout=30)
    sign_in(app, role)
    app.run()
    app.switch_page(page).run()
    assert not app.exception
    return app


def button(app, label):
    [found] = [b for b in app.button if b.label == label]
    return found


def choose(app, patient_id):
    app.selectbox(key="plan_patient").set_value(patient_id).run()
    assert not app.exception


def test_build_a_plan_from_the_library_approve_it_and_get_the_chart():
    pid = seed()
    app = open_page(PLANS)
    choose(app, pid)
    button(app, "Build it myself from the library").click().run()
    k = f"pd{pid}_r1_"
    assert any(s.value == "Draft plan" for s in app.subheader)
    assert app.button(key=k + "approve").disabled  # no exercises yet
    for exercise in ("quad_set", "sit_to_stand"):
        app.selectbox(key=k + "pick").set_value(exercise).run()
        app.button(key=k + "add").click().run()
    assert not app.exception
    assert [t.value for t in app.text_input if t.label.startswith("Exercise ")] == [
        "Static quads (thigh tightening)", "Sit to stand"]
    assert len(app.get("image")) >= 2  # each exercise shows its picture
    app.text_area(key=k + "goals").set_value("Climb stairs without pain").run()
    app.button(key=k + "approve").click().run()
    assert not app.exception
    assert any("Plan approved and saved" in s.value for s in app.success)

    db = database()
    [saved] = db.exercise_plans(pid)
    assert saved["created_by"] == "test-allied"
    assert saved["plan"]["approved_by"] == {"name": "Test Allied", "role": "allied"}
    assert saved["plan"]["goals"] == ["Climb stairs without pain"]
    assert len(db.follow_ups(date.today() + timedelta(days=60), created_by="test-allied")) == 3  # weeks 2, 4, 6
    assert app.get("download_button")  # the patient's chart


def test_draft_with_the_model_shows_red_flags_and_notes_to_check():
    pid = seed()
    app = open_page(PLANS)
    choose(app, pid)
    app.text_area(key="plan_findings").set_value("Low back pain with saddle numbness and new urinary retention")
    with patch("ollama.chat", return_value=model_reply()) as chat:
        button(app, "Draft a plan with the local model").click().run()
    assert not app.exception and chat.called
    assert "Jane" not in chat.call_args.kwargs["messages"][1]["content"]
    assert any("cauda equina" in e.value for e in app.error)
    assert any("Check for knee effusion" in i.value for i in app.info)
    names = [t.value for t in app.text_input if t.label.startswith("Exercise ")]
    assert names == ["Static quads", "Mini squat", "Stationary cycling"]
    # The custom exercise has no picture until the physio adds a photo.
    assert any("No picture" in c.value for c in app.caption)
    k = f"pd{pid}_r1_"
    app.button(key=k + "approve").click().run()
    assert not app.exception
    [saved] = database().exercise_plans(pid)
    assert [e["library_id"] for e in saved["plan"]["exercises"]] == ["quad_set", "mini_squat", ""]
    assert saved["plan"]["model"] == config.MODEL


def test_when_the_model_is_down_the_plan_can_still_be_built_by_hand():
    pid = seed()
    app = open_page(PLANS)
    choose(app, pid)
    with patch("ollama.chat", side_effect=ConnectionError("refused")):
        button(app, "Draft a plan with the local model").click().run()
    assert not app.exception
    assert any("isn't available" in w.value for w in app.warning)
    assert not database().exercise_plans(pid)


def test_an_incomplete_exercise_blocks_approval():
    pid = seed()
    app = open_page(PLANS)
    choose(app, pid)
    button(app, "Build it myself from the library").click().run()
    k = f"pd{pid}_r1_"
    app.button(key=k + "add_own").click().run()
    assert app.button(key=k + "approve").disabled
    assert any("needs a name" in c.value for c in app.caption)
    [name] = [t for t in app.text_input if t.label == "Exercise 1"]
    name.set_value("Walking").run()
    [purpose] = [t for t in app.text_area if t.label.startswith("What it's for")]
    purpose.set_value("Builds stamina.").run()
    [steps] = [t for t in app.text_area if t.label.startswith("How to do it")]
    steps.set_value("Walk at a pace where you can still talk.").run()
    assert not app.button(key=k + "approve").disabled


def test_revising_a_plan_replaces_it():
    pid = seed()
    db = database().as_user("test-allied", "allied")
    first = db.save_exercise_plan(pid, approved_plan())
    app = open_page(PLANS)
    choose(app, pid)
    app.button(key=f"revise_{first}").click().run()
    assert any(s.value == "Revising the plan" for s in app.subheader)
    k = f"pd{pid}_r1_"
    app.button(key=k + "approve").click().run()
    assert not app.exception
    [current] = database().exercise_plans(pid)
    assert current["replaces"] == first


def test_follow_ups_page_marks_reviews_done_and_reschedules_them():
    pid = seed()
    db = database().as_user("test-allied", "allied")
    db.save_exercise_plan(pid, approved_plan(review_weeks=(1, 2), start=date.today() - timedelta(days=9)))
    app = open_page(FOLLOW_UPS)
    assert any(s.value == "Overdue (1)" for s in app.subheader)
    assert any(s.value == "Coming up (1)" for s in app.subheader)
    [overdue, upcoming] = db.follow_ups(date.today() + timedelta(days=14), created_by="test-allied")
    app.text_area(key=f"fu_outcome_{overdue['id']}").set_value("Exercises done most days.")
    app.button(key=f"fu_done_{overdue['id']}").click().run()
    assert not app.exception
    app.button(key=f"fu_move_{upcoming['id']}").click().run()
    assert not app.exception
    left = db.follow_ups(date.today() + timedelta(days=90), created_by="test-allied")
    assert len(left) == 1 and left[0]["follow_up"] > upcoming["follow_up"]
    assert any("Exercises done most days." in n["body"] for n in db.notes(pid, kinds=["Follow-up"]))


def test_follow_ups_page_shows_colleagues_ones_on_request():
    pid = seed()
    database().as_user("someone-else", "nurse").add_note(pid, "Follow-up", "Wound check", "Body", date.today())
    app = open_page(FOLLOW_UPS)
    assert any("No follow-ups due" in i.value for i in app.info)
    app.toggle(key="fu_mine").set_value(False).run()
    assert any("Wound check" in m.value for m in app.markdown)


def test_sign_in_reminds_a_clinician_of_follow_ups_due():
    pid = seed()
    database().as_user("test-allied", "allied").add_note(pid, "Follow-up", "Check", "Body",
                                                         date.today() - timedelta(days=1))
    app = AppTest.from_file(APP, default_timeout=30)
    sign_in(app, "allied")
    app.run()
    assert not app.exception
    assert any("1 follow-up is due or overdue" in t.value for t in app.toast)


def test_dashboard_counts_a_rescheduled_follow_up_once():
    pid = seed()
    db = database().as_user("doc", "doctor")
    note = db.add_note(pid, "Follow-up", "Review", "Body", date.today() + timedelta(days=5))
    db.reschedule_follow_up(note, date.today() + timedelta(days=10))
    app = open_page(DASHBOARD, role="doctor")
    [metric] = [m for m in app.metric if m.label == "Follow-ups due in 30 days"]
    assert metric.value == "1"
