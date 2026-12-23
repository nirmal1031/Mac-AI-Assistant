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
    "edit_records": CLINICIANS,          # patients, visits, symptoms, vitals, files
    "save_assessments": {"doctor", "nurse"},
    "export_patients": {"doctor"},
    "delete_patients": {"doctor"},
    "import_synthetic": {"doctor"},
    "manage_users": {"admin"},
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
