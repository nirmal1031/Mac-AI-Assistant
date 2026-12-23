"""Health reports: building from the record, the AI review prompt, the PDF and cohort tables."""

import json
from datetime import date
from io import BytesIO
from unittest.mock import patch

import pytest

from medassist.auth.roles import PermissionDenied
from medassist.patients.db import PatientDB
from medassist.reports import cohort
from medassist.reports.builder import as_text, build_report, friendly_unit
from medassist.reports.pdf import render_pdf
from medassist.reports.review import ReviewError, review

TODAY = date(2026, 6, 1)


@pytest.fixture
def db(tmp_path):
    database = PatientDB(tmp_path / "p.db", "34" * 32)
    yield database
    database.close()


@pytest.fixture
def jane(db):
    pid = db.add_patient("Jane", "Synthetic", "1980-05-17", "Female", notes="Allergic to penicillin",
                         is_synthetic=True)
    for day, systolic in (("2024-01-10", 150), ("2025-01-10", 142), ("2026-05-01", 128)):
        db.add_observation(pid, "Systolic blood pressure", systolic, "mm[Hg]", recorded_at=f"{day}T09:00:00Z")
    db.add_observation(pid, "Body temperature", 37.2, "Cel", recorded_at="2026-05-01T09:00:00Z")
    db.add_observation(pid, "Heart rate", 99, "/min", recorded_at="2019-01-01T09:00:00Z")  # outside the period
    db.add_condition(pid, "Essential hypertension", "2015-03-01")                        # active, long-standing
    db.add_condition(pid, "Acute bronchitis", "2025-11-01", resolved="2025-11-20")        # resolved in period
    db.add_condition(pid, "Fractured wrist", "2010-01-01", resolved="2010-03-01")         # resolved long ago
    db.add_encounter(pid, "2026-05-01T09:00:00Z", kind="ambulatory", reason="Hypertension review")
    db.add_encounter(pid, "2018-02-01T09:00:00Z", kind="wellness", reason="Old check-up")
    db.add_symptom(pid, "Occasional headache", "mild", recorded_at="2026-05-01T09:05:00Z")
    physio = db.as_user("physio-sam", "allied")
    physio.add_note(pid, "Treatment / exercise plan", "Walking plan", "Walk 30 min, 5 days a week",
                    follow_up="2026-07-01")
    db.save_assessment(pid, "Headache and high BP", {
        "rule_flags": [], "assessment": {"summary": "Likely tension headache", "red_flags": [],
                                         "possible_conditions": [{"name": "Tension headache", "likelihood": "high",
                                                                  "sources": [1]}],
                                         "suggested_next_steps": ["Recheck BP in 2 weeks"]},
        "sources": [{"doc_id": "MED:1", "title": "Headache in hypertension", "url": "https://example.org/1"}],
    }, model="m")
    return pid


def report_for(db, pid, months=24):
    return build_report(db.as_user("dr-bo", "doctor"), pid, months=months, today=TODAY)


def test_report_covers_the_period(db, jane):
    r = report_for(db, jane)
    assert r["patient"]["age"] == 46 and r["patient"]["synthetic"]
    assert r["period"] == {"from": "2024-06-01", "to": "2026-06-01", "months": 24}
    assert r["generated_by"] == "dr-bo" and r["generated_by_role"] == "doctor"
    assert [c["name"] for c in r["active_conditions"]] == ["Essential hypertension"]  # whenever it started
    assert [c["name"] for c in r["resolved_conditions"]] == ["Acute bronchitis"]
    assert [v["reason"] for v in r["visits"]] == ["Hypertension review"]
    assert [s["description"] for s in r["symptoms"]] == ["Occasional headache"]
    assert r["follow_ups"] == [{"date": "2026-07-01", "title": "Walking plan", "author": "physio-sam"}]
    assert r["notes"][0]["role"] == "allied"
    json.dumps(r)  # JSON-ready, so it can be saved on the record


def test_vital_trends_and_units(db, jane):
    vitals = {v["name"]: v for v in report_for(db, jane)["vitals"]}
    assert list(vitals) == ["Systolic blood pressure", "Body temperature"]  # key vitals first; heart rate is too old
    bp = vitals["Systolic blood pressure"]
    assert (bp["first"], bp["latest"], bp["change"], bp["count"], bp["unit"]) == (142, 128, -14, 2, "mmHg")
    assert bp["series"] == [["2025-01-10", 142], ["2026-05-01", 128]]
    assert vitals["Body temperature"]["unit"] == "°C"
    assert len(report_for(db, jane, months=60)["vitals"][0]["series"]) == 3


def test_assessments_keep_their_citations(db, jane):
    a = report_for(db, jane)["assessments"][0]
    assert a["conditions"] == [{"name": "Tension headache", "likelihood": "high", "sources": [1]}]
    assert a["sources"] == [{"number": 1, "title": "Headache in hypertension", "url": "https://example.org/1"}]


def test_reports_need_permission(db, jane):
    with pytest.raises(PermissionDenied):
        build_report(db.as_user("admin", "admin"), jane, today=TODAY)  # reads as the given handle
    with pytest.raises(PermissionDenied):
        db.as_user("admin", "admin").save_report(jane, "t", {})


def test_text_for_the_model_states_trend_direction(db, jane):
    text = as_text(report_for(db, jane, months=60))
    assert "Systolic blood pressure: fell by 22, from 150.0 on 2024-01-10 to 128.0 mmHg" in text
    assert "Body temperature: 37.2 °C on 2026-05-01 (one reading)." in text
    assert "Jane" not in text and "Synthetic" not in text  # the model gets no name
    assert len(as_text(report_for(db, jane), max_chars=200)) < 260


REVIEW = {"summary": "Blood pressure improving.", "trends": ["Systolic fell by 14"], "concerns": [],
          "suggested_follow_up": ["Recheck BP"], "rehabilitation_and_exercise": ["Brisk walking"]}


def test_review_uses_the_local_model_with_a_schema(db, jane):
    reply = {"message": {"content": json.dumps(REVIEW)}}
    with patch("ollama.chat", return_value=reply) as chat:
        result = review(report_for(db, jane))
    assert result["rehabilitation_and_exercise"] == ["Brisk walking"] and result["model"]
    kwargs = chat.call_args.kwargs
    assert kwargs["format"]["required"] == list(REVIEW)  # every field required
    assert "You do not diagnose" in kwargs["messages"][0]["content"]
    assert "Systolic blood pressure" in kwargs["messages"][1]["content"]


def test_review_rejects_malformed_replies(db, jane):
    with patch("ollama.chat", return_value={"message": {"content": "not json"}}):
        with pytest.raises(ReviewError):
            review(report_for(db, jane))


def pdf_text(data):
    pypdf = pytest.importorskip("pypdf")
    return "\n".join(page.extract_text() for page in pypdf.PdfReader(BytesIO(data)).pages)


def test_pdf_contains_the_report(db, jane):
    r = report_for(db, jane)
    r["ai_review"] = {**REVIEW, "model": "m"}
    data = render_pdf(r)
    assert data.startswith(b"%PDF")
    text = pdf_text(data)
    for expected in ("Health report: Jane Synthetic", "Decision support only, not a diagnosis",
                     "SYNTHETIC TEST DATA", "Essential hypertension", "Walking plan", "Tension headache",
                     "Headache in hypertension", "Rehabilitation and exercise to discuss", "Brisk walking",
                     "Prepared by dr-bo"):
        assert expected in text, expected


def test_pdf_of_an_empty_record(db):
    pid = db.add_patient("Empty", "Record", "2000-01-01", "Other", is_synthetic=True)
    text = pdf_text(render_pdf(report_for(db, pid)))
    assert "No measurements in this period" in text and "No visits in this period" in text


def test_pdf_falls_back_to_core_fonts(db, jane, monkeypatch, tmp_path):
    """Without macOS fonts (e.g. on Linux CI) the PDF still renders, replacing unsupported characters."""
    from medassist.reports import pdf
    monkeypatch.setattr(pdf, "UNICODE_FONT", tmp_path / "missing.ttf")
    db.update_patient(jane, first_name="Zoë", last_name="Ωmega")
    text = pdf_text(render_pdf(report_for(db, jane)))
    assert "Zoë" in text and "?mega" in text


def test_report_pdf_with_a_unicode_name(db, jane):
    from medassist.reports import pdf
    if not pdf.UNICODE_FONT.exists():
        pytest.skip("macOS Arial Unicode font not available")
    db.update_patient(jane, first_name="Zoë", last_name="Ωmega")
    assert "Zoë Ωmega" in pdf_text(render_pdf(report_for(db, jane)))


def test_report_saving_and_download_are_audited(db, jane):
    doctor = db.as_user("dr-bo", "doctor")
    r = report_for(db, jane)
    report_id = doctor.save_report(jane, r["title"], r)
    doctor.record_report_download(jane, report_id)
    saved = db.records("reports", jane)[0]
    assert json.loads(saved["content"])["title"] == r["title"] and saved["created_by"] == "dr-bo"
    actions = [(e["action"], e["entity"]) for e in db.audit_log(jane)[:2]]
    assert actions == [("export", "report"), ("create", "report")]


def test_months_before_counts_calendar_months():
    from medassist.reports.builder import months_before
    assert months_before(date(2026, 6, 1), 24) == date(2024, 6, 1)
    assert months_before(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert months_before(date(2024, 3, 31), 1) == date(2024, 2, 29)
    assert months_before(date(2026, 1, 15), 13) == date(2024, 12, 15)


def test_units_are_shown_the_clinical_way():
    assert [friendly_unit(u) for u in ("mm[Hg]", "Cel", "{score}", "kg/m2", "mg/dL", None)] == \
        ["mmHg", "°C", "", "kg/m²", "mg/dL", ""]


# --- Cohort tables for the dashboard ---------------------------------------------
def test_cohort_tables(db, jane):
    omar = db.add_patient("Omar", "Example", "2001-12-01", "Male", is_synthetic=True)
    db.add_condition(omar, "Asthma", "2010-01-01")
    db.add_encounter(omar, "2026-05-20T09:00:00Z", kind="emergency", reason="Wheeze")
    frames = cohort.load(db.as_user("dr-bo", "doctor"), today=TODAY)

    table = cohort.patient_table(frames, today=TODAY).set_index("Name")
    assert table.loc["Jane Synthetic", "Systolic"] == 128 and table.loc["Jane Synthetic", "Active conditions"] == 1
    assert table.loc["Jane Synthetic", "Next follow-up"] == "2026-07-01"
    assert str(table.loc["Omar Example", "Last visit"]) == "2026-05-20"

    assert cohort.filter_patients(frames, sexes=["Male"]) == {omar}
    assert cohort.filter_patients(frames, age_range=(40, 50)) == {jane}
    assert cohort.filter_patients(frames, conditions=["Asthma"]) == {omar}
    only_omar = cohort.restrict(frames, {omar})
    assert set(only_omar["encounters"]["patient_id"]) == {omar}

    visits = cohort.visits_per_month(frames, today=TODAY)
    assert visits["visits"].sum() == 2
    latest, monthly = cohort.measurement(frames, "Systolic blood pressure")
    assert latest["value"].tolist() == [128] and len(monthly) == 3
    assert cohort.top_counts(cohort.active_conditions(frames)["name"])["count"].tolist() == [1, 1]


def test_cohort_needs_clinical_access(db, jane):
    with pytest.raises(PermissionDenied):
        cohort.load(db.as_user("admin", "admin"))
    with pytest.raises(PermissionDenied):
        db.as_user("nurse-amy", "nurse").record_cohort_export(1)  # exporting is for doctors


def test_empty_database_has_no_cohort(db):
    assert cohort.load(db.as_user("dr-bo", "doctor")) is None
