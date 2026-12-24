"""Who may do what. Checked by the database layer, so hiding a button is never the only guard."""

ROLES = {
    "doctor": "Doctor",
    "nurse": "Nurse",
    "allied": "Allied health worker",
    "admin": "Administrator",
}

CLINICIANS = {"doctor", "nurse", "allied"}

PERMISSIONS = {
    "use_symptom_check": CLINICIANS,     # Symptom Check and the Assistant chat
    "view_patients": CLINICIANS,         # admins manage accounts but never see clinical data
    # Allied health workers (physiotherapists, psychologists, counsellors...) record, amend and
    # assess like other clinicians.
    "edit_records": CLINICIANS,          # patients, visits, symptoms, vitals, files, clinical notes
    "save_assessments": CLINICIANS,
    # Medicines commonly used for Symptom Check's possible conditions (no doses), for prescribers.
    "suggest_medicines": {"doctor", "nurse"},
    "create_reports": CLINICIANS,        # build, save and download a patient's health report (PDF)
    "print_exercise_charts": CLINICIANS,  # a patient's exercise chart (PDF), to hand to the patient
    "export_patients": {"doctor"},
    "delete_patients": {"doctor"},
    "import_synthetic": {"doctor"},
    "manage_users": {"admin"},
    "choose_model": {"admin"},           # which local model the whole Mac uses (Settings)
    # A second person approves account changes that could open patient records (new accounts,
    # password resets, role changes, reactivation), so no single administrator can sign in as a
    # clinician. Doctors can approve too, so a practice with one administrator still works.
    "approve_account_changes": {"admin", "doctor"},
    "view_audit_log": {"admin"},         # the whole log; clinicians see one patient's log
    "use_literature": CLINICIANS | {"admin"},
}


class PermissionDenied(Exception):
    pass


def can(role, permission):
    """True if ``role`` has ``permission``. Unknown permissions are never granted."""
    return role in PERMISSIONS.get(permission, ())


def require(role, permission):
    if not can(role, permission):
        raise PermissionDenied(f"A {ROLES.get(role, role)} account can't do this ({permission.replace('_', ' ')}).")
