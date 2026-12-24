"""The encrypted patient database (SQLCipher: the whole file is AES-256 encrypted).

Every read and change of a patient's record is written to an append-only audit log with
the acting user, so access can be reviewed later. Records imported from Synthea are marked
synthetic, and synthetic and real patients are never mixed in one database.
"""

import base64
import copy
import functools
import json
import threading
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path

import sqlcipher3

from medassist import config
from medassist.auth.roles import can, require

SEXES = ("Female", "Male", "Other", "Unknown")

SCHEMA = """
CREATE TABLE IF NOT EXISTS patients (
    id           INTEGER PRIMARY KEY,
    external_id  TEXT UNIQUE,          -- e.g. the Synthea patient id
    first_name   TEXT NOT NULL,
    last_name    TEXT NOT NULL,
    birth_date   TEXT NOT NULL,        -- ISO date
    sex          TEXT NOT NULL,
    notes        TEXT NOT NULL DEFAULT '',
    is_synthetic INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS encounters (
    id          INTEGER PRIMARY KEY,
    patient_id  INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    external_id TEXT UNIQUE,
    started_at  TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT '',   -- e.g. ambulatory, emergency, inpatient
    reason      TEXT NOT NULL DEFAULT '',
    notes       TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS symptoms (
    id           INTEGER PRIMARY KEY,
    patient_id   INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    encounter_id INTEGER REFERENCES encounters(id) ON DELETE SET NULL,
    recorded_at  TEXT NOT NULL,
    description  TEXT NOT NULL,
    severity     TEXT NOT NULL DEFAULT ''   -- mild / moderate / severe
);
CREATE TABLE IF NOT EXISTS observations (
    id           INTEGER PRIMARY KEY,
    patient_id   INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    encounter_id INTEGER REFERENCES encounters(id) ON DELETE SET NULL,
    recorded_at  TEXT NOT NULL,
    name         TEXT NOT NULL,             -- e.g. "Heart rate"
    value        REAL,
    value_text   TEXT NOT NULL DEFAULT '',
    unit         TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS conditions (
    id           INTEGER PRIMARY KEY,
    patient_id   INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    encounter_id INTEGER REFERENCES encounters(id) ON DELETE SET NULL,
    name         TEXT NOT NULL,
    onset        TEXT NOT NULL,
    resolved     TEXT                       -- NULL while active
);
CREATE TABLE IF NOT EXISTS attachments (
    id           INTEGER PRIMARY KEY,
    patient_id   INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    filename     TEXT NOT NULL,
    mime_type    TEXT NOT NULL,
    data         BLOB NOT NULL,
    added_at     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assessments (
    id           INTEGER PRIMARY KEY,
    patient_id   INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    created_at   TEXT NOT NULL,
    created_by   TEXT NOT NULL,
    presentation TEXT NOT NULL,
    result_json  TEXT NOT NULL,             -- the Assessment, as JSON
    model        TEXT NOT NULL
);
-- Written clinical records: assessments, progress notes, exercise plans, follow-ups. Never
-- overwritten: an amendment is a new row pointing at the version it replaces.
CREATE TABLE IF NOT EXISTS clinical_notes (
    id           INTEGER PRIMARY KEY,
    patient_id   INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    created_at   TEXT NOT NULL,
    created_by   TEXT NOT NULL,
    author_role  TEXT NOT NULL,
    kind         TEXT NOT NULL,
    title        TEXT NOT NULL,
    body         TEXT NOT NULL,
    follow_up    TEXT,                      -- ISO date of the next review, if any
    amends       INTEGER REFERENCES clinical_notes(id),
    amend_reason TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS reports (
    id           INTEGER PRIMARY KEY,
    patient_id   INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    created_at   TEXT NOT NULL,
    created_by   TEXT NOT NULL,
    title        TEXT NOT NULL,
    content      TEXT NOT NULL
);
-- Approved home exercise plans (medassist/rehab/plan.py), as JSON. Never overwritten: a revised
-- plan is a new row pointing at the one it replaces. note_id is the plan's clinical note and
-- follow_ups the ids of its review notes (JSON list), so a revision can cancel open reviews.
CREATE TABLE IF NOT EXISTS exercise_plans (
    id           INTEGER PRIMARY KEY,
    patient_id   INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    created_at   TEXT NOT NULL,
    created_by   TEXT NOT NULL,
    author_role  TEXT NOT NULL,
    plan_json    TEXT NOT NULL,
    note_id      INTEGER REFERENCES clinical_notes(id),
    follow_ups   TEXT NOT NULL DEFAULT '[]',
    replaces     INTEGER REFERENCES exercise_plans(id)
);
-- Append-only: no code path updates or deletes rows. patient_id is kept as plain text so
-- the trail survives deleting the patient.
CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY,
    at         TEXT NOT NULL,
    user       TEXT NOT NULL,
    action     TEXT NOT NULL,               -- view / create / update / delete / export / import
    entity     TEXT NOT NULL,
    entity_id  TEXT,
    patient_id TEXT,
    detail     TEXT NOT NULL DEFAULT ''
);
CREATE TRIGGER IF NOT EXISTS audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
-- Accounts (see medassist/auth/users.py). Never deleted, only deactivated, so the audit
-- log's user names always refer to a real account.
CREATE TABLE IF NOT EXISTS users (
    id                   INTEGER PRIMARY KEY,
    username             TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name         TEXT NOT NULL,
    role                 TEXT NOT NULL,
    password_hash        TEXT NOT NULL,     -- Argon2id; the password itself is never stored
    active               INTEGER NOT NULL DEFAULT 1,
    must_change_password INTEGER NOT NULL DEFAULT 0,
    failed_attempts      INTEGER NOT NULL DEFAULT 0,
    locked_until         TEXT,
    created_at           TEXT NOT NULL,
    last_login           TEXT
);
-- Account changes that could give someone access to patient records wait here until a second
-- person approves them (medassist/auth/users.py). The temporary password is never stored.
CREATE TABLE IF NOT EXISTS account_requests (
    id             INTEGER PRIMARY KEY,
    kind           TEXT NOT NULL,      -- create, reset_password, change_role, reactivate
    username       TEXT NOT NULL COLLATE NOCASE,
    display_name   TEXT,
    role           TEXT,
    requested_by   TEXT NOT NULL,
    requested_at   TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'pending',   -- pending, approved, rejected, cancelled
    decided_by     TEXT,
    decided_at     TEXT,
    note           TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS observations_by_patient ON observations(patient_id, name, recorded_at);
CREATE INDEX IF NOT EXISTS audit_by_patient ON audit_log(patient_id, at);
"""

# Tables whose rows belong to one patient, in the order an export lists them.
PATIENT_TABLES = ("encounters", "symptoms", "observations", "conditions", "clinical_notes", "attachments",
                  "assessments", "reports", "exercise_plans")

NOTE_KINDS = ("Assessment", "Progress note", "Treatment / exercise plan", "Counselling session", "Follow-up")


class PatientDBError(Exception):
    """The database could not be opened (wrong key) or a request was invalid."""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _iso_date(value):
    if isinstance(value, date):
        return value.isoformat()
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError as e:
        raise PatientDBError(f"Not a valid date: {value!r}") from e


def needs(permission):
    """Method decorator: the acting user's role must have ``permission``.

    A PatientDB opened directly (role None) is the system itself: imports, tests and the
    login screen. The UI always works through ``as_user``, which sets a role.
    """
    def decorate(method):
        @functools.wraps(method)
        def checked(self, *args, **kwargs):
            if self.role is not None:
                require(self.role, permission)
            return method(self, *args, **kwargs)
        return checked
    return decorate


def age_on(birth_date, on=None):
    born, on = date.fromisoformat(birth_date), on or date.today()
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


class PatientDB:
    def __init__(self, path, key, user=None):
        """Open (or create) the database at ``path`` with the hex ``key``."""
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.user = user or config.DEFAULT_USER
        self.role = None  # None: system access; see as_user()
        # Re-entrant so a batch() can hold it across many writes.
        self._lock = threading.RLock()
        # Shared by every as_user() handle (copy.copy keeps the same dict), so a handle made
        # during a batch still sees it: ident of the thread running batch(), if any.
        self._batch = {"thread": None}
        self._db = sqlcipher3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlcipher3.Row
        self._db.execute(f"PRAGMA key = \"x'{_check_key(key)}'\"")
        try:
            self._db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except sqlcipher3.DatabaseError as e:
            self._db.close()
            raise PatientDBError("The patient database can't be opened with this key.") from e
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript(SCHEMA)

    def close(self):
        self._db.close()

    def as_user(self, username, role):
        """A handle that acts as one signed-in user: their name goes in the audit log and
        their role limits what they can do. It shares this connection and its lock."""
        handle = copy.copy(self)
        handle.user, handle.role = username, role
        return handle

    # --- Internals -----------------------------------------------------------
    def _rows(self, sql, args=()):
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args)]

    def _write(self, sql, args, audit):
        """Run one statement and its audit entry in a single transaction; return lastrowid.

        Inside batch() the statement joins the batch's transaction and is audited by the
        batch's summary entries instead of one entry per row.
        """
        if self._in_my_batch():
            return self._db.execute(sql, args).lastrowid
        with self._lock, self._db:
            row_id = self._db.execute(sql, args).lastrowid
            entry = {**audit, "entity_id": audit.get("entity_id", row_id)}
            if entry["entity"] == "patient":
                entry.setdefault("patient_id", row_id)
            self._audit(**entry)
            return row_id

    @contextmanager
    def batch(self):
        """Group many writes into one transaction (all or nothing), e.g. for an import.

        Per-row audit entries are skipped; the caller records summaries with audit_summary().
        """
        with self._lock:
            self._batch["thread"] = threading.get_ident()
            try:
                with self._db:
                    yield self
            finally:
                self._batch["thread"] = None

    def _in_my_batch(self):
        # Only the thread that opened the batch (and holds the lock) may join it; other
        # sessions wait for the lock and write in their own audited transactions.
        return self._batch["thread"] == threading.get_ident()

    @needs("import_synthetic")
    def audit_summary(self, action, entity, patient_id, detail):
        """Add one audit entry, e.g. to summarise a batch for a patient."""
        if self._in_my_batch():
            self._audit(action, entity, patient_id, patient_id, detail)
        else:
            with self._lock, self._db:
                self._audit(action, entity, patient_id, patient_id, detail)

    def _audit(self, action, entity, entity_id=None, patient_id=None, detail=""):
        self._db.execute(
            "INSERT INTO audit_log (at, user, action, entity, entity_id, patient_id, detail) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (_now(), self.user, action, entity, None if entity_id is None else str(entity_id),
             None if patient_id is None else str(patient_id), detail),
        )

    @needs("view_patients")
    def record_view(self, patient_id, detail="opened record"):
        """Log that the current user looked at a patient's record."""
        with self._lock, self._db:
            self._audit("view", "patient", patient_id, patient_id, detail)

    # --- Patients ------------------------------------------------------------
    def has_real_patients(self):
        return bool(self._rows("SELECT 1 FROM patients WHERE is_synthetic = 0 LIMIT 1"))

    def has_synthetic_patients(self):
        return bool(self._rows("SELECT 1 FROM patients WHERE is_synthetic = 1 LIMIT 1"))

    @needs("edit_records")
    def add_patient(self, first_name, last_name, birth_date, sex, notes="", *, is_synthetic=False,
                    external_id=None):
        first_name, last_name = first_name.strip(), last_name.strip()
        if not first_name or not last_name:
            raise PatientDBError("First and last name are required")
        if sex not in SEXES:
            raise PatientDBError(f"Sex must be one of {', '.join(SEXES)}")
        # Synthetic and real records must never share a database.
        if is_synthetic and self.has_real_patients():
            raise PatientDBError("This database holds real patients; synthetic records can't be added to it.")
        if not is_synthetic and self.has_synthetic_patients():
            raise PatientDBError("This is a synthetic development database; real patients can't be added to it.")
        now = _now()
        return self._write(
            "INSERT INTO patients (external_id, first_name, last_name, birth_date, sex, notes, "
            "is_synthetic, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (external_id, first_name, last_name, _iso_date(birth_date), sex, notes, int(is_synthetic), now, now),
            {"action": "create", "entity": "patient"},
        )

    @needs("edit_records")
    def update_patient(self, patient_id, **fields):
        allowed = {"first_name", "last_name", "birth_date", "sex", "notes"}
        unknown = set(fields) - allowed
        if unknown:
            raise PatientDBError(f"Can't update {', '.join(sorted(unknown))}")
        if "sex" in fields and fields["sex"] not in SEXES:
            raise PatientDBError(f"Sex must be one of {', '.join(SEXES)}")
        if "birth_date" in fields:
            fields["birth_date"] = _iso_date(fields["birth_date"])
        if not fields:
            return
        assignments = ", ".join(f"{name} = ?" for name in fields)
        self._write(
            f"UPDATE patients SET {assignments}, updated_at = ? WHERE id = ?",
            (*fields.values(), _now(), patient_id),
            {"action": "update", "entity": "patient", "entity_id": patient_id, "patient_id": patient_id,
             "detail": "changed " + ", ".join(sorted(fields))},
        )

    @needs("view_patients")
    def get_patient(self, patient_id):
        rows = self._rows("SELECT * FROM patients WHERE id = ?", (patient_id,))
        return rows[0] if rows else None

    @needs("view_patients")
    def list_patients(self, search=""):
        like = f"%{search.strip()}%"
        return self._rows(
            "SELECT * FROM patients WHERE first_name || ' ' || last_name LIKE ? OR external_id LIKE ? "
            "ORDER BY last_name, first_name", (like, like))

    @needs("delete_patients")
    def delete_patient(self, patient_id):
        """Delete a patient and everything recorded about them. The audit trail is kept."""
        patient = self.get_patient(patient_id)
        if not patient:
            raise PatientDBError("No such patient")
        with self._lock, self._db:
            self._db.execute("DELETE FROM patients WHERE id = ?", (patient_id,))
            self._audit("delete", "patient", patient_id, patient_id, "deleted record and all its data")

    # --- Clinical records ----------------------------------------------------
    @needs("edit_records")
    def add_encounter(self, patient_id, started_at, kind="", reason="", notes="", external_id=None):
        return self._write(
            "INSERT INTO encounters (patient_id, external_id, started_at, kind, reason, notes) VALUES (?, ?, ?, ?, ?, ?)",
            (patient_id, external_id, str(started_at), kind, reason, notes),
            {"action": "create", "entity": "encounter", "patient_id": patient_id},
        )

    @needs("edit_records")
    def add_symptom(self, patient_id, description, severity="", recorded_at=None, encounter_id=None):
        if not description.strip():
            raise PatientDBError("Describe the symptom")
        return self._write(
            "INSERT INTO symptoms (patient_id, encounter_id, recorded_at, description, severity) VALUES (?, ?, ?, ?, ?)",
            (patient_id, encounter_id, str(recorded_at or _now()), description.strip(), severity),
            {"action": "create", "entity": "symptom", "patient_id": patient_id},
        )

    @needs("edit_records")
    def add_observation(self, patient_id, name, value=None, unit="", value_text="", recorded_at=None,
                        encounter_id=None):
        return self._write(
            "INSERT INTO observations (patient_id, encounter_id, recorded_at, name, value, value_text, unit) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (patient_id, encounter_id, str(recorded_at or _now()), name, value, value_text, unit),
            {"action": "create", "entity": "observation", "patient_id": patient_id, "detail": name},
        )

    @needs("edit_records")
    def add_condition(self, patient_id, name, onset, resolved=None, encounter_id=None):
        return self._write(
            "INSERT INTO conditions (patient_id, encounter_id, name, onset, resolved) VALUES (?, ?, ?, ?, ?)",
            (patient_id, encounter_id, name, str(onset), None if resolved is None else str(resolved)),
            {"action": "create", "entity": "condition", "patient_id": patient_id},
        )

    @needs("edit_records")
    def add_attachment(self, patient_id, filename, mime_type, data):
        return self._write(
            "INSERT INTO attachments (patient_id, filename, mime_type, data, added_at) VALUES (?, ?, ?, ?, ?)",
            (patient_id, filename, mime_type, data, _now()),
            {"action": "create", "entity": "attachment", "patient_id": patient_id, "detail": filename},
        )

    @needs("save_assessments")
    def save_assessment(self, patient_id, presentation, result, model):
        """Store a Symptom Check result (a pydantic Assessment or a dict) on the patient's record."""
        result_json = result.model_dump_json() if hasattr(result, "model_dump_json") else json.dumps(result)
        return self._write(
            "INSERT INTO assessments (patient_id, created_at, created_by, presentation, result_json, model) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (patient_id, _now(), self.user, presentation, result_json, model),
            {"action": "create", "entity": "assessment", "patient_id": patient_id},
        )

    @needs("view_patients")
    def records(self, table, patient_id):
        """All rows of one patient-owned table for a patient, newest first."""
        if table not in PATIENT_TABLES:
            raise PatientDBError(f"Unknown table {table!r}")
        order = {"encounters": "started_at", "conditions": "onset", "attachments": "added_at",
                 "assessments": "created_at", "reports": "created_at",
                 "clinical_notes": "created_at", "exercise_plans": "created_at"}.get(table, "recorded_at")
        columns = "id, patient_id, filename, mime_type, added_at" if table == "attachments" else "*"
        return self._rows(f"SELECT {columns} FROM {table} WHERE patient_id = ? ORDER BY {order} DESC", (patient_id,))

    # --- Clinical notes ------------------------------------------------------
    def _check_note(self, kind, title, body, follow_up):
        if kind not in NOTE_KINDS:
            raise PatientDBError(f"Note type must be one of {', '.join(NOTE_KINDS)}")
        if not title.strip() or not body.strip():
            raise PatientDBError("A note needs a title and some text")
        return None if follow_up in (None, "") else _iso_date(follow_up)

    @needs("edit_records")
    def add_note(self, patient_id, kind, title, body, follow_up=None):
        follow_up = self._check_note(kind, title, body, follow_up)
        return self._write(
            "INSERT INTO clinical_notes (patient_id, created_at, created_by, author_role, kind, title, body, follow_up) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (patient_id, _now(), self.user, self.role or "system", kind, title.strip(), body.strip(), follow_up),
            {"action": "create", "entity": "clinical_note", "patient_id": patient_id, "detail": kind},
        )

    @needs("edit_records")
    def amend_note(self, note_id, body, reason, title=None, follow_up=None):
        """Replace a note with a corrected version. The original is kept, linked by ``amends``."""
        rows = self._rows("SELECT * FROM clinical_notes WHERE id = ?", (note_id,))
        if not rows:
            raise PatientDBError("No such note")
        original = rows[0]
        if self._rows("SELECT 1 FROM clinical_notes WHERE amends = ?", (note_id,)):
            raise PatientDBError("This note has already been amended; amend its latest version")
        if not reason.strip():
            raise PatientDBError("Say why the note is being amended")
        title = original["title"] if title is None else title
        follow_up = self._check_note(original["kind"], title, body, follow_up)
        return self._write(
            "INSERT INTO clinical_notes (patient_id, created_at, created_by, author_role, kind, title, body, "
            "follow_up, amends, amend_reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (original["patient_id"], _now(), self.user, self.role or "system", original["kind"], title.strip(),
             body.strip(), follow_up, note_id, reason.strip()),
            {"action": "amend", "entity": "clinical_note", "patient_id": original["patient_id"],
             "detail": f"amends note {note_id}: {reason.strip()}"},
        )

    @needs("view_patients")
    def notes(self, patient_id, kinds=None):
        """Current notes (latest version of each), newest first, each with ``history``: the
        versions it replaced, newest first."""
        rows = self._rows("SELECT * FROM clinical_notes WHERE patient_id = ? ORDER BY id", (patient_id,))
        by_id = {r["id"]: r for r in rows}
        replaced = {r["amends"] for r in rows if r["amends"]}
        current = []
        for row in reversed(rows):
            if row["id"] in replaced or (kinds and row["kind"] not in kinds):
                continue
            history, earlier = [], row["amends"]
            while earlier:
                history.append(by_id[earlier])
                earlier = by_id[earlier]["amends"]
            current.append({**row, "history": history})
        return current

    def _insert_note(self, patient_id, kind, title, body, follow_up=None):
        """Add a note inside the caller's transaction, with its audit entry."""
        follow_up = self._check_note(kind, title, body, follow_up)
        note_id = self._db.execute(
            "INSERT INTO clinical_notes (patient_id, created_at, created_by, author_role, kind, title, body, follow_up) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (patient_id, _now(), self.user, self.role or "system", kind, title.strip(), body.strip(), follow_up),
        ).lastrowid
        self._audit("create", "clinical_note", note_id, patient_id, kind)
        return note_id

    def _open_follow_up(self, note_id):
        """The latest version of a note if it still has a follow-up date, else None."""
        while True:
            newer = self._rows("SELECT * FROM clinical_notes WHERE amends = ?", (note_id,))
            if not newer:
                rows = self._rows("SELECT * FROM clinical_notes WHERE id = ?", (note_id,))
                return rows[0] if rows and rows[0]["follow_up"] else None
            note_id = newer[0]["id"]

    # --- Follow-ups ----------------------------------------------------------
    @needs("view_patients")
    def follow_ups(self, until, created_by=None):
        """Open follow-ups (latest note versions with a date) due on or before ``until``, soonest
        first, with the patient's name; only ``created_by``'s if given."""
        sql = ("SELECT n.*, p.first_name, p.last_name, p.birth_date, p.sex, p.is_synthetic FROM clinical_notes n "
               "JOIN patients p ON p.id = n.patient_id WHERE n.follow_up IS NOT NULL AND n.follow_up <= ? "
               "AND NOT EXISTS (SELECT 1 FROM clinical_notes later WHERE later.amends = n.id)")
        args = [_iso_date(until)]
        if created_by:
            sql += " AND n.created_by = ?"
            args.append(created_by)
        return self._rows(sql + " ORDER BY n.follow_up, n.id", args)

    @needs("edit_records")
    def complete_follow_up(self, note_id, outcome=""):
        """Mark a follow-up done: a new version of the note without a date, saying who did it."""
        note = self._open_follow_up(note_id)
        if not note or note["id"] != note_id:
            raise PatientDBError("This follow-up has already been done, changed or cancelled")
        done = f"Done on {date.today().isoformat()} by {self.user}." + (f" {outcome.strip()}" if outcome.strip() else "")
        return self.amend_note(note_id, f"{note['body']}\n\n{done}", "Follow-up done", follow_up=None)

    @needs("edit_records")
    def reschedule_follow_up(self, note_id, new_date):
        note = self._open_follow_up(note_id)
        if not note or note["id"] != note_id:
            raise PatientDBError("This follow-up has already been done, changed or cancelled")
        return self.amend_note(note_id, note["body"], "Follow-up rescheduled", follow_up=new_date)

    # --- Exercise plans ------------------------------------------------------
    @needs("edit_records")
    def save_exercise_plan(self, patient_id, plan, replaces=None):
        """Save an approved plan, with a clinical note and one follow-up per review date, in one
        transaction. A revision (``replaces``) cancels the old plan's open follow-ups."""
        from medassist.rehab import plan as rehab_plan
        if not self.get_patient(patient_id):
            raise PatientDBError("No such patient")
        issues = rehab_plan.problems(plan)
        if issues:
            raise PatientDBError(" ".join(issues))
        dates = [_iso_date(d) for d in plan["review_dates"]]
        old = None
        if replaces is not None:
            rows = self._rows("SELECT * FROM exercise_plans WHERE id = ? AND patient_id = ?", (replaces, patient_id))
            if not rows:
                raise PatientDBError("The plan being revised isn't on this patient's record")
            if self._rows("SELECT 1 FROM exercise_plans WHERE replaces = ?", (replaces,)):
                raise PatientDBError("That plan has already been revised; revise its latest version")
            old = rows[0]
        with self._lock, self._db:
            if old:
                for note_id in json.loads(old["follow_ups"]):
                    note = self._open_follow_up(note_id)
                    if note:
                        self._db.execute(
                            "INSERT INTO clinical_notes (patient_id, created_at, created_by, author_role, kind, title, "
                            "body, follow_up, amends, amend_reason) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)",
                            (patient_id, _now(), self.user, self.role or "system", note["kind"], note["title"],
                             note["body"] + "\n\nCancelled: the exercise plan was revised.", note["id"],
                             "Exercise plan revised"))
                        self._audit("amend", "clinical_note", note["id"], patient_id,
                                    f"amends note {note['id']}: Exercise plan revised")
            title = "Exercise plan" + (" (revised)" if old else "")
            note_id = self._insert_note(patient_id, "Treatment / exercise plan", title, rehab_plan.as_text(plan))
            follow_ups = [
                self._insert_note(patient_id, "Follow-up", f"Exercise plan review {n} of {len(dates)}",
                                  f"Review progress with the exercise plan started on {plan['start_date']}: how often "
                                  "the exercises were done, pain and function, and whether to progress them.", when)
                for n, when in enumerate(dates, 1)]
            plan_id = self._db.execute(
                "INSERT INTO exercise_plans (patient_id, created_at, created_by, author_role, plan_json, note_id, "
                "follow_ups, replaces) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (patient_id, _now(), self.user, self.role or "system", json.dumps(plan), note_id,
                 json.dumps(follow_ups), replaces)).lastrowid
            self._audit("create", "exercise_plan", plan_id, patient_id,
                        f"{len(plan['exercises'])} exercises, {len(dates)} reviews"
                        + (f", revises plan {replaces}" if old else ""))
        return plan_id

    @needs("view_patients")
    def exercise_plans(self, patient_id):
        """Current plans (not yet revised), newest first, each with its ``plan`` dict and the
        ``history`` of versions it replaced."""
        rows = self._rows("SELECT * FROM exercise_plans WHERE patient_id = ? ORDER BY id", (patient_id,))
        by_id = {r["id"]: {**r, "plan": json.loads(r["plan_json"])} for r in rows}
        replaced = {r["replaces"] for r in rows if r["replaces"]}
        current = []
        for row in reversed(list(by_id.values())):
            if row["id"] in replaced:
                continue
            history, earlier = [], row["replaces"]
            while earlier:
                history.append(by_id[earlier])
                earlier = by_id[earlier]["replaces"]
            current.append({**row, "history": history})
        return current

    @needs("print_exercise_charts")
    def record_chart_print(self, patient_id, plan_id):
        """Log that an exercise chart left the app as a PDF."""
        with self._lock, self._db:
            self._audit("export", "exercise_plan", plan_id, patient_id, "exercise chart downloaded as PDF")

    @needs("view_patients")
    def get_attachment(self, attachment_id):
        rows = self._rows("SELECT * FROM attachments WHERE id = ?", (attachment_id,))
        return rows[0] if rows else None

    @needs("view_patients")
    def observation_names(self, patient_id):
        return [r["name"] for r in self._rows(
            "SELECT DISTINCT name FROM observations WHERE patient_id = ? ORDER BY name", (patient_id,))]

    # --- Reports and the dashboard ------------------------------------------
    @needs("create_reports")
    def save_report(self, patient_id, title, content):
        """Keep a generated report (JSON-ready dict) on the patient's record."""
        return self._write(
            "INSERT INTO reports (patient_id, created_at, created_by, title, content) VALUES (?, ?, ?, ?, ?)",
            (patient_id, _now(), self.user, title, json.dumps(content)),
            {"action": "create", "entity": "report", "patient_id": patient_id, "detail": "health report"},
        )

    @needs("create_reports")
    def record_report_download(self, patient_id, report_id=None):
        """Log that a report left the app as a PDF (report_id None: an unsaved preview)."""
        with self._lock, self._db:
            self._audit("export", "report", report_id, patient_id, "health report downloaded as PDF")

    @needs("view_patients")
    def cohort(self, table):
        """Every row of one patient-owned table, across all patients (for the dashboard).
        Attachments come without their bytes."""
        if table not in PATIENT_TABLES + ("patients",):
            raise PatientDBError(f"Unknown table {table!r}")
        columns = "id, patient_id, filename, mime_type, added_at" if table == "attachments" else "*"
        return self._rows(f"SELECT {columns} FROM {table}")

    @needs("export_patients")
    def record_cohort_export(self, patients):
        with self._lock, self._db:
            self._audit("export", "dashboard", detail=f"downloaded the cohort table ({patients} patients)")

    @needs("choose_model")
    def record_model_change(self, old, new):
        """Log a change of the local model every user's assessments now come from."""
        with self._lock, self._db:
            self._audit("change", "setting", "model", detail=f"model {old} -> {new}")

    @needs("view_patients")
    def record_dashboard_view(self, detail="opened the cohort dashboard"):
        with self._lock, self._db:
            self._audit("view", "dashboard", detail=detail)

    # --- Export and audit ----------------------------------------------------
    @needs("export_patients")
    def export_patient(self, patient_id):
        """Everything about one patient as a JSON-ready dict (attachments base64-encoded)."""
        patient = self.get_patient(patient_id)
        if not patient:
            raise PatientDBError("No such patient")
        export = {"exported_at": _now(), "exported_by": self.user, "patient": patient}
        for table in PATIENT_TABLES:
            rows = self._rows(f"SELECT * FROM {table} WHERE patient_id = ?", (patient_id,))
            for row in rows:
                if table == "attachments":
                    row["data"] = base64.b64encode(row["data"]).decode()
                if table == "assessments":
                    row["result"] = json.loads(row.pop("result_json"))
                if table == "exercise_plans":
                    row["plan"] = json.loads(row.pop("plan_json"))
            export[table] = rows
        with self._lock, self._db:
            self._audit("export", "patient", patient_id, patient_id, "full record exported")
        return export

    def audit_log(self, patient_id=None, limit=500):
        """One patient's audit trail (clinicians), or the whole log (administrators)."""
        if self.role is not None:
            require(self.role, "view_patients" if patient_id is not None else "view_audit_log")
        if patient_id is None:
            rows = self._rows("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))
            if self.role is not None and not can(self.role, "view_patients"):
                # Administrators see who did what to which record, never clinical detail
                # (amendment reasons, file names, measurement names).
                for row in rows:
                    if row["patient_id"] is not None:
                        row["detail"] = ""
            return rows
        return self._rows("SELECT * FROM audit_log WHERE patient_id = ? ORDER BY id DESC LIMIT ?",
                          (str(patient_id), limit))


def _check_key(key):
    """Only a 64-character hex key is accepted, so it can be inlined in the PRAGMA safely."""
    if not isinstance(key, str) or len(key) != 64 or any(c not in "0123456789abcdefABCDEF" for c in key):
        raise PatientDBError("The database key must be 64 hexadecimal characters")
    return key
