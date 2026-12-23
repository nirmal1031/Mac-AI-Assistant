"""Sign-in gate, run by app.py before any page: first-run setup, sign-in, forced password
change, inactivity sign-out, and the signed-in user's sidebar."""

import time

import streamlit as st

from medassist import config
from medassist.auth import users
from medassist.auth.roles import ROLES
from medassist.patients.db import PatientDBError
from medassist.patients.keystore import KeystoreError
from medassist.ui.common import get_patient_db

PRIVACY_NOTE = ("Accounts control who can use MedAssist on this Mac. Patient data is encrypted on disk with a "
                "key kept in your macOS Keychain, so also keep your Mac account locked when you step away.")


def _sign_out(db, reason):
    user = st.session_state.pop("user", None)
    if user:
        users.record_logout(db, user["username"], reason)
    # Clear everything a previous user saw or typed, so the next person starts clean.
    for key in list(st.session_state.keys()):
        del st.session_state[key]
    st.session_state["signed_out_reason"] = reason


def _first_run(db):
    st.title("🩺 Welcome to MedAssist")
    st.write("Create the administrator account. The administrator creates accounts for doctors, nurses and "
             "allied health workers, and can't see patient records.")
    with st.form("first_admin"):
        username = st.text_input("Username")
        name = st.text_input("Your name")
        password = st.text_input("Password", type="password", help=f"At least {users.MIN_PASSWORD_LENGTH} characters.")
        again = st.text_input("Password again", type="password")
        if st.form_submit_button("Create administrator", type="primary"):
            if password != again:
                st.error("The passwords don't match.")
            else:
                try:
                    st.session_state["user"] = users.create_first_admin(db, username, name, password)
                    st.session_state["last_activity"] = time.time()
                    st.rerun()
                except users.AuthError as e:
                    st.error(str(e))
    st.caption(PRIVACY_NOTE)


def _sign_in(db):
    st.title("🩺 Sign in to MedAssist")
    reason = st.session_state.pop("signed_out_reason", None)
    if reason == "inactivity":
        st.info(f"You were signed out after {config.SESSION_TIMEOUT_MINUTES} minutes without activity.")
    with st.form("sign_in"):
        username = st.text_input("Username", key="login_username")
        password = st.text_input("Password", type="password", key="login_password")
        if st.form_submit_button("Sign in", type="primary"):
            try:
                st.session_state["user"] = users.authenticate(db, username, password)
                st.session_state["last_activity"] = time.time()
                st.rerun()
            except users.AuthError as e:
                st.error(str(e))
    st.caption(PRIVACY_NOTE)


def password_change_form(db, user, key, required=False):
    with st.form(key, clear_on_submit=True):
        if required:
            st.info("Choose a new password to continue. Your administrator set a temporary one.")
        current = st.text_input("Current password", type="password")
        new = st.text_input("New password", type="password", help=f"At least {users.MIN_PASSWORD_LENGTH} characters.")
        again = st.text_input("New password again", type="password")
        if st.form_submit_button("Change password", type="primary"):
            if new != again:
                st.error("The new passwords don't match.")
                return
            try:
                users.change_password(db, user["username"], current, new)
                st.session_state["user"] = users.get_user(db, user["username"])
                st.toast("Password changed.")
                st.rerun()
            except users.AuthError as e:
                st.error(str(e))


@st.fragment(run_every=30)
def _inactivity_watch():
    """Re-checked every 30 s while the window is open, so an idle screen doesn't stay visible."""
    if time.time() - st.session_state.get("last_activity", 0) > config.SESSION_TIMEOUT_MINUTES * 60:
        st.rerun(scope="app")


def require_login():
    """Return the signed-in user, or draw the sign-in screen and stop the page."""
    try:
        db = get_patient_db()
    except (KeystoreError, PatientDBError) as e:
        st.error(f"MedAssist can't open its database: {e}")
        st.stop()

    if not users.has_users(db):
        _first_run(db)
        st.stop()

    user = st.session_state.get("user")
    if user:
        current = users.get_user(db, user["username"])
        if not current or not current["active"]:
            _sign_out(db, "account deactivated")
            user = None
        elif time.time() - st.session_state.get("last_activity", 0) > config.SESSION_TIMEOUT_MINUTES * 60:
            _sign_out(db, "inactivity")
            user = None
        else:
            # Role or name changes by an administrator apply on the next interaction.
            user = st.session_state["user"] = current
            st.session_state["last_activity"] = time.time()
    if not user:
        _sign_in(db)
        st.stop()

    if user["must_change_password"]:
        st.title("Choose a new password")
        password_change_form(db, user, "forced_password_change", required=True)
        st.stop()

    with st.sidebar:
        st.markdown(f"**{user['display_name']}**  \n{ROLES[user['role']]}")
        if st.button("Sign out", key="sign_out"):
            _sign_out(db, "signed out")
            st.rerun()
    _inactivity_watch()
    return user
