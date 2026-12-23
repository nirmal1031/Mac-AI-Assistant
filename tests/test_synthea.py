"""Importing Synthea's CSV export (a trimmed sample of real Synthea output is in fixtures/)."""

from pathlib import Path

import pytest

from medassist.patients import synthea
from medassist.patients.db import PatientDB, PatientDBError

FIXTURE = Path(__file__).parent / "fixtures" / "synthea"


@pytest.fixture
def db(tmp_path):
    return PatientDB(tmp_path / "p.db", "cd" * 32)


def test_import_marks_every_patient_synthetic_and_cleans_names(db):
    counts = synthea.import_csv(db, FIXTURE)
    patients = db.list_patients()
    assert counts["patients"] == 3 == len(patients)
    assert all(p["is_synthetic"] for p in patients)
    assert not any(ch.isdigit() for p in patients for ch in p["first_name"] + p["last_name"])
    assert {p["sex"] for p in patients} <= {"Female", "Male"}


def test_import_keeps_clinical_data_and_drops_social_findings(db):
    synthea.import_csv(db, FIXTURE)
    conditions = [c["name"] for p in db.list_patients() for c in db.records("conditions", p["id"])]
    assert conditions, "fixture has clinical conditions"
    assert not any(synthea.NON_CLINICAL.search(name) for name in conditions)
    assert not any(name.endswith(")") for name in conditions)  # "(disorder)" tags removed

    names = {o["name"] for p in db.list_patients() for o in db.records("observations", p["id"])}
    assert names and names <= set(synthea.OBSERVATIONS.values())
    assert all(isinstance(o["value"], float) for p in db.list_patients() for o in db.records("observations", p["id"]))


def test_import_is_audited_once_per_patient(db):
    counts = synthea.import_csv(db, FIXTURE)
    log = db.audit_log()
    assert len(log) == counts["patients"]
    assert all(e["action"] == "import" and "Synthea" in e["detail"] for e in log)


def test_importing_twice_adds_nothing(db):
    synthea.import_csv(db, FIXTURE)
    assert synthea.import_csv(db, FIXTURE) == {"patients": 0, "encounters": 0, "conditions": 0, "observations": 0}


def test_max_patients(db):
    assert synthea.import_csv(db, FIXTURE, max_patients=1)["patients"] == 1
    assert synthea.import_csv(db, FIXTURE)["patients"] == 2  # the rest


def test_missing_files_are_reported(db, tmp_path):
    with pytest.raises(PatientDBError, match="patients.csv is missing"):
        synthea.import_csv(db, tmp_path)


def test_synthea_cannot_be_imported_into_a_real_database(db):
    db.add_patient("Real", "Person", "1980-01-01", "Female")
    with pytest.raises(PatientDBError, match="holds real patients"):
        synthea.import_csv(db, FIXTURE)
    assert len(db.list_patients()) == 1  # nothing partially imported
