"""Phase 6 review fixes: nothing about the app or its patients leaves the Mac."""

import os
import tomllib
from pathlib import Path

import pytest

from medassist import config
from medassist.patients.db import PatientDB

ROOT = Path(__file__).resolve().parents[1]


def test_streamlit_config_keeps_the_app_private():
    """Found by the Phase 6 review agent: usage statistics were on, and `streamlit run`
    listened on every network interface."""
    settings = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text())
    assert settings["browser"]["gatherUsageStats"] is False
    assert settings["server"]["address"] == "127.0.0.1"
    assert settings["client"]["disableDataExport"] is True


def test_desktop_app_passes_the_same_privacy_options():
    """The bundled app doesn't read .streamlit/config.toml, so desktop.py must set them."""
    source = (ROOT / "desktop.py").read_text()
    settings = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text())
    namespace = {}
    start = source.index("PRIVACY_OPTIONS = {")
    exec(source[start:source.index("}", start) + 1], namespace)
    options = namespace["PRIVACY_OPTIONS"]
    assert options["browser.gatherUsageStats"] is settings["browser"]["gatherUsageStats"] is False
    assert options["client.disableDataExport"] is settings["client"]["disableDataExport"] is True
    assert '"server.address": "127.0.0.1"' in source
    assert 'webview.settings["ALLOW_DOWNLOADS"] = True' in source


def test_ollama_is_pinned_to_this_mac():
    import medassist  # noqa: F401  (sets the variable on import)
    assert os.environ["OLLAMA_HOST"] == "http://127.0.0.1:11434"


def test_no_cloud_models():
    for model in (config.MODEL, config.VISION_MODEL, config.EMBED_MODEL):
        assert not model.endswith(("-cloud", ":cloud")), model


@pytest.fixture
def db(tmp_path):
    database = PatientDB(tmp_path / "p.db", "56" * 32)
    yield database
    database.close()


def test_admins_audit_view_hides_clinical_detail(db):
    """Found by the Phase 6 review agent: amendment reasons and file names reached admins."""
    pid = db.add_patient("Jane", "Synthetic", "1980-05-17", "Female", is_synthetic=True)
    note = db.add_note(pid, "Assessment", "t", "b")
    db.amend_note(note, "b2", reason="wrong patient: meant John Roe")
    db.add_attachment(pid, "Jane_Doe_result.pdf", "application/pdf", b"x")
    db.save_report(pid, "Health report: Jane Synthetic", {})

    admin_view = db.as_user("admin", "admin").audit_log()
    assert not any("John Roe" in e["detail"] or "Jane" in e["detail"] for e in admin_view)
    assert {e["action"] for e in admin_view} >= {"amend", "create"}  # still shows who did what
    doctor_view = db.as_user("dr", "doctor").audit_log(pid)
    assert any("John Roe" in e["detail"] for e in doctor_view)  # clinicians keep the full trail
    assert not any("Jane Synthetic" in e["detail"] for e in doctor_view)  # names aren't logged at all


def test_only_import_can_write_audit_summaries(db):
    from medassist.auth.roles import PermissionDenied
    with pytest.raises(PermissionDenied):
        db.as_user("admin", "admin").audit_summary("import", "patient", 1, "forged entry")


def test_unknown_usernames_are_not_recorded(db):
    """What people type as a username is sometimes their password."""
    from medassist.auth import users
    users.create_first_admin(db, "admin", "Ada Admin", "correct horse battery")
    with pytest.raises(users.AuthError):
        users.authenticate(db, "MySecretPassw0rd!", "whatever")
    entry = db.audit_log()[0]
    assert entry["action"] == "login_failed" and "MySecretPassw0rd" not in str(entry)


def test_assistant_chat_is_decision_support():
    from medassist.core import llm
    assert "You do not diagnose" in llm.SYSTEM_PROMPT
