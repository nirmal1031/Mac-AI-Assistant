import pandas as pd
import streamlit as st

from medassist import config
from medassist.auth import users
from medassist.core import models
from medassist.auth.roles import ROLES, can
from medassist.ui.auth import password_change_form
from medassist.ui.common import get_session_db

st.title("⚙️ Settings")
db = get_session_db()
me = st.session_state["user"]
is_admin = can(me["role"], "manage_users")
is_approver = can(me["role"], "approve_account_changes")

with st.expander("Change my password"):
    password_change_form(db, me, "own_password_change")


def model_section():
    """Which local model MedAssist uses; administrators can switch to a larger one."""
    current = models.chat_model()
    st.subheader("AI model")
    st.markdown(f"Assessments, plans, reviews and the Assistant use **{current}**"
                + (" (the default)." if current == config.MODEL else ", chosen for this Mac."))
    memory = models.mac_memory_gb()
    if memory:
        tier = [text for gb, text in models.MEMORY_GUIDE if gb <= memory] or [models.MEMORY_GUIDE[0][1]]
        st.caption(f"This Mac has {memory} GB of memory, which suits models {tier[-1]}. Larger models give "
                   "more careful answers but take longer. Every model runs on this Mac only.")
    if not can(me["role"], "choose_model"):
        st.caption("An administrator can change the model.")
        return
    notice = st.session_state.pop("model_notice", None)
    if notice:
        st.success(notice)
    try:
        installed = models.installed()
    except Exception as e:
        st.warning(f"Ollama isn't responding, so the installed models can't be listed ({e}).")
        return
    names = [m["name"] for m in installed]
    for name in (config.MODEL, current):
        if name not in names:
            names.append(name)
    by_name = {m["name"]: m for m in installed}

    def label(name):
        m = by_name.get(name)
        parts = [name] + ([m["parameters"]] if m and m["parameters"] else []) + ([f"{m['size_gb']} GB"] if m else [])
        return " · ".join(parts) + (" (default)" if name == config.MODEL else "") + \
            (" (in use)" if name == current else "")

    chosen = st.selectbox("Model", names, index=names.index(current), format_func=label, key="model_choice")
    problems = models.check(chosen) if chosen != current else []
    for problem in problems:
        st.error(problem)
    if chosen in by_name and (warning := models.fit_warning(by_name[chosen]["size_gb"], memory)):
        st.warning(warning)
    for note in models.notes(chosen) if not problems else []:
        st.caption(note)
    st.caption("Changing the model affects every user on this Mac. Check a few cases you know well before "
               "relying on a new model; the emergency checks and allergy rules don't depend on it.")
    if st.button("Use this model", key="use_model", type="primary", disabled=chosen == current or bool(problems)):
        try:
            models.set_chat_model(None if chosen == config.MODEL else chosen)
        except models.ModelChoiceError as e:
            st.error(str(e))
        else:
            db.record_model_change(current, chosen)
            st.session_state["model_notice"] = f"MedAssist now uses {chosen}."
            st.rerun()

    with st.expander("Download another model"):
        st.caption("Type a model name from ollama.com/library, e.g. a larger size of the default model. Only the "
                   "name is sent to ollama.com; no patient data is. Large models take a while to download.")
        wanted = st.text_input("Model name", key="model_to_pull", placeholder="name:size")
        if st.button("Download", key="pull_model", disabled=not wanted.strip()):
            bar = st.progress(0.0, text=f"Downloading {wanted.strip()}...")
            try:
                for status, done in models.pull(wanted):
                    bar.progress(done if done is not None else 0.0, text=f"{wanted.strip()}: {status}")
            except models.ModelChoiceError as e:
                st.error(str(e))
            else:
                st.session_state["model_notice"] = f"Downloaded {wanted.strip()}. Choose it above to use it."
                st.rerun()


model_section()

if not (is_admin or is_approver):
    st.stop()


def when(value):
    return str(value or "")[:16].replace("T", " ")


def describe(request):
    what = users.REQUEST_KINDS[request["kind"]]
    if request["kind"] == "create":
        return f"{what}: **{request['username']}** ({request['display_name']}, {ROLES[request['role']]})"
    if request["kind"] == "change_role":
        return f"{what}: **{request['username']}** → {ROLES[request['role']]}"
    return f"{what}: **{request['username']}**"


def run(action, success=None):
    """Run an account action and rerun the page, or show its error."""
    try:
        action()
    except users.AuthError as e:
        st.error(str(e))
        return False
    if success:
        st.session_state["account_notice"] = success
    st.rerun()


NO_APPROVER = ("Nobody can approve this: approvals need an active administrator or doctor other than "
               "you and the person it's about. Add one, or on this Mac run "
               "`python scripts/recover_account.py USERNAME` to reset a password as the owner (it's audited).")


# A temporary password stays on screen until it's dismissed, then it's gone for good: it is
# never stored. (In user testing a one-line notice at the top of the page was easy to miss.)
@st.dialog("Temporary password", dismissible=False, width="medium")
def show_temporary_password(username, password):
    st.markdown(f"Temporary password for **{username}**:")
    st.code(password, language=None)  # has a copy button
    st.warning("Copy it now and give it to them privately. It is not stored anywhere and can't be "
               "shown again. They must choose their own password when they first sign in.")
    if st.button("I've given it to them or saved it", type="primary", key="dismiss_password"):
        st.session_state.pop("issued_password", None)
        st.rerun()


issued = st.session_state.get("issued_password")
if issued:
    show_temporary_password(*issued)
notice = st.session_state.pop("account_notice", None)
if notice:
    st.info(notice)

# --- Approvals: administrators and doctors -------------------------------------------
if is_approver:
    st.subheader("Approvals")
    st.caption("Account changes that could open patient records need a second person. You can't approve "
               "your own requests or requests about your own account. Check with the person first.")
    pending = [r for r in users.list_requests(db) if not r["expired"]]
    if not pending:
        st.write("Nothing is waiting for approval.")
    for request in pending:
        with st.container(border=True):
            st.markdown(f"{describe(request)}  \nRequested by {request['requested_by']} "
                        f"on {when(request['requested_at'])}")
            if not request["can_approve"]:
                st.caption("Someone else has to approve this one.")
                continue
            c1, c2 = st.columns(2)
            if c1.button("Approve", key=f"approve_{request['id']}", type="primary"):
                def approve(request=request):
                    password = users.approve_request(db, request["id"])
                    if password:
                        st.session_state["issued_password"] = (request["username"], password)
                run(approve, success=f"Approved: {users.REQUEST_KINDS[request['kind']].lower()} "
                                     f"for {request['username']}.")
            if c2.button("Reject", key=f"reject_{request['id']}"):
                run(lambda request=request: users.reject_request(db, request["id"]),
                    success=f"Rejected the request for {request['username']}.")

if not is_admin:
    st.stop()

# --- Accounts: administrators ----------------------------------------------------------
needs_approval = users.approval_required(db)
st.subheader("Accounts")
accounts = users.list_users(db)
st.dataframe(pd.DataFrame([{
    "Username": u["username"], "Name": u["display_name"], "Role": ROLES[u["role"]],
    "Active": "yes" if u["active"] else "no", "Last sign-in": when(u["last_login"]) or "never",
} for u in accounts]), hide_index=True, width="stretch")
if needs_approval:
    st.caption("New accounts, password resets, role changes and reactivations are sent for approval by "
               "another administrator or a doctor, who receives any temporary password.")
else:
    st.caption("Until there is a doctor or a second administrator, your account changes apply straight "
               "away. After that, a second person approves them.")

col_new, col_edit = st.columns(2)
with col_new.form("create_user", clear_on_submit=True):
    st.markdown("**Create an account**")
    username = st.text_input("Username")
    name = st.text_input("Name")
    role = st.selectbox("Role", list(ROLES), format_func=ROLES.get)
    st.caption("The approver receives the person's temporary password." if needs_approval else
               "You don't choose a password: a temporary one appears after you create the account.")
    if st.form_submit_button("Request account" if needs_approval else "Create account"):
        if needs_approval:
            run(lambda: users.request_change(db, "create", username, display_name=name, role=role),
                success=f"Requested an account for {username.strip()}. It needs approval.")
        else:
            password = users.temporary_password()

            def create():
                users.create_user(db, username, name, role, password)
                st.session_state["issued_password"] = (username.strip(), password)
            run(create)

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
            def save():
                requested = []
                if needs_approval and new_role != account["role"]:
                    users.request_change(db, "change_role", chosen, role=new_role)
                    requested.append(f"role → {ROLES[new_role]}")
                if needs_approval and active and not account["active"]:
                    users.request_change(db, "reactivate", chosen)
                    requested.append("reactivation")
                direct_role = None if needs_approval else new_role
                direct_active = (False if not active else None) if needs_approval else active
                users.update_user(db, chosen, role=direct_role, active=direct_active)
                st.session_state["account_notice"] = (
                    f"Requested {' and '.join(requested)} for {chosen}. It needs approval."
                    if requested else f"Updated {chosen}.")
            run(save)
        if c2.button("Request password reset" if needs_approval else "Reset password", key="reset_password"):
            if needs_approval:
                run(lambda: users.request_change(db, "reset_password", chosen),
                    success=f"Requested a password reset for {chosen}. It needs approval.")
            else:
                password = users.temporary_password()

                def reset():
                    users.reset_password(db, chosen, password)
                    st.session_state["issued_password"] = (chosen, password)
                run(reset)

mine = [r for r in users.list_requests(db, status=None) if r["requested_by"].lower() == me["username"].lower()]
if mine:
    st.markdown("**My requests**")
    for request in mine[:20]:
        status = "expired" if request["expired"] else request["status"]
        cols = st.columns([4, 1])
        decided = f" by {request['decided_by']}" if request["decided_by"] else ""
        cols[0].markdown(f"{describe(request)} · {status}{decided} · {when(request['requested_at'])}")
        if request["status"] == "pending" and not request["expired"] and not request["possible_approvers"]:
            cols[0].warning(NO_APPROVER)
        if request["status"] == "pending" and cols[1].button("Withdraw", key=f"withdraw_{request['id']}"):
            run(lambda request=request: users.reject_request(db, request["id"]),
                success=f"Withdrew the request for {request['username']}.")

st.subheader("Audit log")
st.caption("Every sign-in, account change, and view or change of a patient record. It can't be edited.")
entries = db.audit_log(limit=1000)
st.dataframe(pd.DataFrame([{
    "When": when(e["at"]), "User": e["user"], "Action": e["action"], "What": e["entity"],
    "Which": e["entity_id"], "Patient": e["patient_id"], "Detail": e["detail"],
} for e in entries]), hide_index=True, width="stretch")
