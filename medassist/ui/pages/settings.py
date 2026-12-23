import secrets

import pandas as pd
import streamlit as st

from medassist.auth import users
from medassist.auth.roles import ROLES, can
from medassist.ui.auth import password_change_form
from medassist.ui.common import get_session_db

st.title("⚙️ Settings")
db = get_session_db()
me = st.session_state["user"]

with st.expander("Change my password"):
    password_change_form(db, me, "own_password_change")

if not can(me["role"], "manage_users"):
    st.stop()


def temporary_password():
    """A random temporary password to read out or hand over; it must be changed at first sign-in."""
    return "-".join(secrets.token_urlsafe(4) for _ in range(4))


def when(value):
    return str(value or "")[:16].replace("T", " ")


st.subheader("Accounts")
accounts = users.list_users(db)
st.dataframe(pd.DataFrame([{
    "Username": u["username"], "Name": u["display_name"], "Role": ROLES[u["role"]],
    "Active": "yes" if u["active"] else "no", "Last sign-in": when(u["last_login"]) or "never",
} for u in accounts]), hide_index=True, width="stretch")

# A temporary password is shown once, right after it is set, then forgotten.
issued = st.session_state.pop("issued_password", None)
if issued:
    st.success(f"Temporary password for **{issued[0]}**: `{issued[1]}`  \nGive it to them privately. "
               "They must choose a new one when they first sign in. It won't be shown again.")

col_new, col_edit = st.columns(2)
with col_new.form("create_user", clear_on_submit=True):
    st.markdown("**Create an account**")
    username = st.text_input("Username")
    name = st.text_input("Name")
    role = st.selectbox("Role", list(ROLES), format_func=ROLES.get)
    if st.form_submit_button("Create account"):
        password = temporary_password()
        try:
            users.create_user(db, username, name, role, password)
            st.session_state["issued_password"] = (username.strip(), password)
            st.rerun()
        except users.AuthError as e:
            st.error(str(e))

with col_edit:
    st.markdown("**Change an account**")
    by_name = {u["username"]: u for u in accounts}
    chosen = st.selectbox("Account", list(by_name), index=None, placeholder="Choose an account", key="edit_account")
    if chosen:
        account = by_name[chosen]
        new_role = st.selectbox("Role", list(ROLES), index=list(ROLES).index(account["role"]),
                                format_func=ROLES.get, key="edit_role")
        active = st.checkbox("Active (can sign in)", value=bool(account["active"]), key="edit_active")
        c1, c2 = st.columns(2)
        if c1.button("Save", key="save_account"):
            try:
                users.update_user(db, chosen, role=new_role, active=active)
                st.toast(f"Updated {chosen}.")
                st.rerun()
            except users.AuthError as e:
                st.error(str(e))
        if c2.button("Reset password", key="reset_password"):
            password = temporary_password()
            users.reset_password(db, chosen, password)
            st.session_state["issued_password"] = (chosen, password)
            st.rerun()

st.subheader("Audit log")
st.caption("Every sign-in, account change, and view or change of a patient record. It can't be edited.")
entries = db.audit_log(limit=1000)
st.dataframe(pd.DataFrame([{
    "When": when(e["at"]), "User": e["user"], "Action": e["action"], "What": e["entity"],
    "Which": e["entity_id"], "Patient": e["patient_id"], "Detail": e["detail"],
} for e in entries]), hide_index=True, width="stretch")
