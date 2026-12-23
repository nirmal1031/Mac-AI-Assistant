"""The sign-in gate in app.py: first run, sign-in, forced password change, inactivity,
deactivation, role-based pages, and the administrator's account management."""

import time
from pathlib import Path

from streamlit.testing.v1 import AppTest

from medassist import config
from medassist.auth import users
from medassist.patients import keystore
from medassist.patients.db import PatientDB
from tests.fakes import TEST_PASSWORD, sign_in

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def new_app():
    return AppTest.from_file(APP, default_timeout=30)


def database():
    return PatientDB(config.PATIENTS_PATH, keystore.get_or_create_key())


def fields(app):
    return {t.label: t for t in app.text_input}


def titles(app):
    return [t.value for t in app.title]


def press(app, label):
    next(b for b in app.button if b.label == label).click().run()
    assert not app.exception


def test_first_run_creates_the_administrator():
    app = new_app()
    app.run()
    assert "Welcome" in titles(app)[0]
    f = fields(app)
    f["Username"].set_value("admin")
    f["Your name"].set_value("Ada Admin")
    f["Password"].set_value(TEST_PASSWORD)
    f["Password again"].set_value(TEST_PASSWORD)
    press(app, "Create administrator")
    assert app.session_state["user"]["role"] == "admin"
    assert users.get_user(database(), "admin")["role"] == "admin"


def test_no_page_is_shown_until_someone_signs_in():
    sign_in(new_app(), "doctor")  # an account exists, but this app isn't signed in
    app = new_app()
    app.run()
    assert titles(app) == ["🩺 Sign in to MedAssist"]
    assert not app.text_area  # the Symptom Check page didn't run


def test_signing_in_with_the_wrong_and_right_password():
    sign_in(new_app(), "nurse")
    app = new_app()
    app.run()
    app.text_input(key="login_username").set_value("test-nurse")
    app.text_input(key="login_password").set_value("not the password")
    press(app, "Sign in")
    assert any("Wrong username or password" in e.value for e in app.error)

    app.text_input(key="login_password").set_value(TEST_PASSWORD)
    press(app, "Sign in")
    assert app.session_state["user"]["username"] == "test-nurse"
    assert "🩺 Symptom Check" in titles(app)


def test_a_temporary_password_must_be_changed_first():
    db = database()
    users.create_user(db, "newnurse", "New Nurse", "nurse", "temporary pass 123")
    app = new_app()
    app.session_state["user"] = users.get_user(db, "newnurse")
    app.session_state["last_activity"] = time.time()
    app.run()
    assert titles(app) == ["Choose a new password"]
    f = fields(app)
    f["Current password"].set_value("temporary pass 123")
    f["New password"].set_value("my own new passphrase")
    f["New password again"].set_value("my own new passphrase")
    press(app, "Change password")
    assert "🩺 Symptom Check" in titles(app)


def test_inactivity_signs_the_user_out_and_clears_the_session():
    app = new_app()
    sign_in(app, "doctor")
    app.run()
    app.session_state["symptom_text"] = "something a previous user typed"
    app.session_state["last_activity"] = time.time() - config.SESSION_TIMEOUT_MINUTES * 60 - 1
    app.run()
    assert titles(app) == ["🩺 Sign in to MedAssist"]
    assert any("without activity" in i.value for i in app.info)
    assert "symptom_text" not in app.session_state
    assert database().audit_log()[0]["detail"] == "inactivity"


def test_a_deactivated_account_is_signed_out_at_its_next_action():
    app = new_app()
    sign_in(app, "nurse")
    app.run()
    db = database()
    users.update_user(db, "test-nurse", active=False)
    app.run()
    assert titles(app) == ["🩺 Sign in to MedAssist"]


def test_sign_out_button():
    app = new_app()
    sign_in(app, "doctor")
    app.run()
    app.sidebar.button(key="sign_out").click().run()
    assert titles(app) == ["🩺 Sign in to MedAssist"]
    assert database().audit_log()[0]["action"] == "logout"


def test_admins_get_account_pages_not_clinical_ones():
    app = new_app()
    sign_in(app, "admin")
    app.run()
    assert not app.exception
    assert titles(app) == ["📚 Literature"]  # the first page an administrator may use
    app.switch_page("medassist/ui/pages/settings.py").run()
    assert not app.exception
    assert any(s.value == "Accounts" for s in app.subheader)


def test_clinicians_cannot_manage_accounts():
    app = new_app()
    sign_in(app, "doctor")
    app.run()
    app.switch_page("medassist/ui/pages/settings.py").run()
    assert not app.exception
    assert not any(s.value == "Accounts" for s in app.subheader)


def shown_password(app, username):
    """The temporary password in the pop-up for ``username``, or None."""
    if not any(f"Temporary password for **{username}**" in m.value for m in app.markdown):
        return None
    return app.code[0].value


def test_admin_creates_an_account_and_sees_its_temporary_password_once():
    app = new_app()
    sign_in(app, "admin")
    app.run()
    app.switch_page("medassist/ui/pages/settings.py").run()
    f = fields(app)
    f["Username"].set_value("drlee")
    f["Name"].set_value("Dr Lee")
    press(app, "Create account")
    temporary = shown_password(app, "drlee")
    assert temporary
    assert users.authenticate(database(), "drlee", temporary)["must_change_password"]
    # User testing: the old one-line notice vanished on the next click and was missed. The
    # pop-up stays until it is dismissed, then the password is gone for good.
    app.run()
    assert shown_password(app, "drlee") == temporary
    press(app, "I've given it to them or saved it")
    assert shown_password(app, "drlee") is None and "issued_password" not in app.session_state
    app.run()
    assert shown_password(app, "drlee") is None


def test_reset_goes_through_a_second_person_who_alone_sees_the_password():
    """The Phase 6 review found one administrator could reset a doctor's password and use it."""
    doctor_app, admin_app = new_app(), new_app()
    sign_in(doctor_app, "doctor", "drlee")
    sign_in(doctor_app, "doctor", "drkim")  # the approver
    sign_in(admin_app, "admin")
    admin_app.run()
    admin_app.switch_page("medassist/ui/pages/settings.py").run()
    admin_app.selectbox(key="edit_account").set_value("drlee").run()
    press(admin_app, "Request password reset")
    assert any("needs approval" in i.value for i in admin_app.info)
    assert shown_password(admin_app, "drlee") is None and not admin_app.code  # the admin never sees it
    assert not any(b.label == "Approve" for b in admin_app.button)  # and can't approve their own request

    doctor_app.run()
    doctor_app.switch_page("medassist/ui/pages/settings.py").run()
    assert not any(s.value == "Accounts" for s in doctor_app.subheader)  # doctors approve, not manage
    press(doctor_app, "Approve")
    temporary = shown_password(doctor_app, "drlee")
    assert temporary
    assert users.authenticate(database(), "drlee", temporary)["must_change_password"]

    admin_app.run()
    assert any("Reset password: **drlee** · approved by drkim" in m.value for m in admin_app.markdown)


def test_nurses_see_no_approvals():
    app = new_app()
    sign_in(app, "nurse")
    app.run()
    app.switch_page("medassist/ui/pages/settings.py").run()
    assert not app.exception
    assert not any(s.value in ("Approvals", "Accounts") for s in app.subheader)


def test_admin_is_told_when_nobody_can_approve_a_request():
    """Found in user testing: one admin and one doctor, and the doctor's reset can't be approved."""
    app = new_app()
    sign_in(app, "doctor", "drsolo")
    sign_in(app, "admin")
    app.run()
    app.switch_page("medassist/ui/pages/settings.py").run()
    app.selectbox(key="edit_account").set_value("drsolo").run()
    press(app, "Request password reset")
    assert any("Nobody can approve this" in w.value and "recover_account.py" in w.value for w in app.warning)


def test_create_form_explains_where_the_password_comes_from():
    app = new_app()
    sign_in(app, "admin")
    app.run()
    app.switch_page("medassist/ui/pages/settings.py").run()
    assert any("temporary one appears after you create" in c.value for c in app.caption)
