"""Home exercise plans: drafted by the local model, edited and approved by the clinician.

A plan is a plain dict, the same in the editor, the database and the printed chart:

    {"goals": [str], "exercises": [exercise], "stop_signs": [str], "weeks": int,
     "start_date": "YYYY-MM-DD", "review_dates": ["YYYY-MM-DD"], "clinician_notes": [str],
     "model": str or ""}

and an exercise is

    {"name", "library_id" ("" if not in the library), "purpose", "instructions": [str],
     "sets", "reps", "hold_seconds", "frequency", "progression", "cautions": [str],
     "photo_id": attachment id of the clinician's own photo, or None}

The model may suggest any exercise (owner's choice). Library exercises keep the library's
reviewed steps, so the words always match the picture; the model's "what it's for" line,
dose and progression are tailored to the patient. Decision support: nothing is saved or
printed until the clinician approves it.
"""

import re
from datetime import date, timedelta

from pydantic import BaseModel, ValidationError

from medassist import config
from medassist.core import llm, models, safety
from medassist.rehab.library import BY_ID, EXERCISES

EQUIPMENT = ("chair", "wall", "step", "towel", "cushion", "resistance band", "light weights")
ALWAYS_AVAILABLE = ("chair", "wall", "floor")
PLAN_WEEKS = (2, 4, 6, 8, 12)
MAX_EXERCISES = 8
LIMITS = {"sets": (1, 10), "reps": (0, 50), "hold_seconds": (0, 300)}

SYSTEM_PROMPT = """\
You help a physiotherapist or other clinician draft a home exercise plan for one patient. The \
clinician reviews, edits and approves every plan. You do not diagnose or prescribe.

You get the clinician's findings and goals, the patient's age and record, the equipment the \
patient has, the plan length, and a catalogue of exercises that have pictures.

Rules:
- Choose 3 to 6 exercises that suit the findings and goals, easiest first.
- Prefer catalogue exercises, because they have pictures: set library_id to the catalogue id \
and name to its name. When nothing in the catalogue fits, you may add another exercise: set \
library_id to "" and write clear instructions.
- Use only equipment the patient has. A chair, a wall and the floor are always available.
- purpose: one or two plain sentences, written to the patient, saying what the exercise does \
for their own problem, e.g. "Strengthens the thigh muscles that support your knee, so stairs \
get easier." No jargon, no diagnosis.
- instructions: 2 to 5 short steps in plain words ("Lie on your back...").
- sets, reps and hold_seconds: a safe starting dose. reps is 0 for a held position; \
hold_seconds is 0 when nothing is held.
- frequency: how often, e.g. "Once a day" or "3 times a week".
- progression: how and when to make it harder over the plan.
- cautions: what to watch for and when to stop, specific to this exercise and patient.
- goals: 1 to 3 goals in plain words.
- stop_signs: when to stop all the exercises and contact the clinician or a doctor, e.g. new \
numbness or weakness, severe or worsening pain, chest pain or breathlessness, calf swelling.
- review_weeks: when the clinician should review progress, in weeks from the start, within \
the plan length, e.g. [2, 4, 6].
- clinician_notes: short points for the clinician only: anything in the findings to check \
before exercising (red flags, reasons not to exercise) and assumptions you made. [] if none.
- Never state or imply a diagnosis. Describe problems the way the clinician did.
"""


# Every field is required: with optional fields the model tends to leave lists out entirely.
class DraftExercise(BaseModel):
    name: str
    library_id: str
    purpose: str
    instructions: list[str]
    sets: int
    reps: int
    hold_seconds: int
    frequency: str
    progression: str
    cautions: list[str]


class DraftPlan(BaseModel):
    goals: list[str]
    exercises: list[DraftExercise]
    stop_signs: list[str]
    review_weeks: list[int]
    clinician_notes: list[str]


class PlanError(llm.ModelError):
    """The model's reply could not be turned into a plan."""


DEFAULT_STOP_SIGNS = [
    "Pain that is severe, or worse the next day and not settling.",
    "New numbness, tingling or weakness in your arms or legs.",
    "Chest pain, unusual breathlessness, or feeling faint.",
    "A hot, swollen or red calf.",
]


# --- The library --------------------------------------------------------------
def _key(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


_NAMES = {}
for _e in EXERCISES:
    for _name in (_e.name, _e.id.replace("_", " "), *_e.aliases):
        _NAMES.setdefault(_key(_name), _e.id)


def match_library(library_id, name=""):
    """The library id for a suggested exercise: its own id if valid, else a match by name."""
    if library_id in BY_ID:
        return library_id
    return _NAMES.get(_key(name)) or _NAMES.get(_key(re.sub(r"\(.*?\)", "", name or ""))) or ""


def catalogue():
    """The library as the model sees it: one line per exercise."""
    return "\n".join(f"{e.id} | {e.name} | {e.region} | equipment: {', '.join(e.equipment) or 'none'}"
                     for e in EXERCISES)


def from_library(library_id):
    """A plan exercise filled in from the library, with its default dose."""
    e = BY_ID[library_id]
    return {"name": e.name, "library_id": e.id, "purpose": e.purpose, "instructions": list(e.steps),
            "sets": e.sets, "reps": e.reps, "hold_seconds": e.hold_seconds, "frequency": e.frequency,
            "progression": "", "cautions": list(e.cautions), "photo_id": None}


def blank_exercise():
    return {"name": "", "library_id": "", "purpose": "", "instructions": [], "sets": 2, "reps": 10,
            "hold_seconds": 0, "frequency": "Once a day", "progression": "", "cautions": [], "photo_id": None}


# --- Checking a plan ----------------------------------------------------------
def _clean_list(items):
    return [str(i).strip() for i in items or [] if str(i).strip()]


def _clamp(value, low, high):
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return low


def normalise_exercise(raw):
    """Tidy one exercise from the model or the editor: library match, limits, no blank lines."""
    ex = {**blank_exercise(), **{k: v for k, v in dict(raw).items() if v is not None}}
    ex["name"] = str(ex["name"]).strip()
    ex["library_id"] = match_library(ex.get("library_id", ""), ex["name"])
    for field in ("purpose", "frequency", "progression"):
        ex[field] = str(ex[field]).strip()
    ex["instructions"], ex["cautions"] = _clean_list(ex["instructions"]), _clean_list(ex["cautions"])
    for field, (low, high) in LIMITS.items():
        ex[field] = _clamp(ex[field], low, high)
    if ex["library_id"]:
        lib = BY_ID[ex["library_id"]]
        # The library's reviewed steps always go with its picture.
        ex["name"] = ex["name"] or lib.name
        ex["instructions"] = ex["instructions"] or list(lib.steps)
        ex["purpose"] = ex["purpose"] or lib.purpose
        ex["cautions"] = list(dict.fromkeys(list(lib.cautions) + ex["cautions"]))
        ex["frequency"] = ex["frequency"] or lib.frequency
        if ex["reps"] == 0 and ex["hold_seconds"] == 0:
            ex["reps"], ex["hold_seconds"] = lib.reps, lib.hold_seconds
    # Anything else with no reps and no hold is timed or continuous (walking, cycling): its
    # frequency says how long, e.g. "Daily, 10 minutes".
    return ex


def review_dates(start, weeks):
    """ISO dates ``weeks`` (a list of week numbers) after ``start``."""
    start = date.fromisoformat(str(start))
    return [(start + timedelta(weeks=int(w))).isoformat() for w in sorted(set(weeks))]


def default_review_weeks(weeks):
    return [w for w in (2, 4, 6, 8, 12) if w <= weeks] or [weeks]


def problems(plan):
    """Why ``plan`` can't be approved yet (empty list: it can)."""
    found = []
    if not plan["exercises"]:
        found.append("Add at least one exercise.")
    for n, ex in enumerate(plan["exercises"], 1):
        label = ex["name"] or f"Exercise {n}"
        if not ex["name"]:
            found.append(f"Exercise {n} needs a name.")
        if not ex["purpose"]:
            found.append(f"{label}: say what it's for.")
        if not ex["instructions"]:
            found.append(f"{label}: add the steps.")
    if not plan["stop_signs"]:
        found.append("Add when to stop and get help.")
    return found


def dose(ex):
    """The dose in plain words, e.g. "3 sets of 10, hold each for 5 seconds. Once a day."
    With no reps and no hold the exercise is timed or continuous, and the frequency says it all."""
    amount = ""
    if ex["reps"]:
        amount = f"{ex['sets']} {'set' if ex['sets'] == 1 else 'sets'} of {ex['reps']}"
        if ex["hold_seconds"]:
            amount += f", hold each for {ex['hold_seconds']} seconds"
    elif ex["hold_seconds"]:
        amount = f"Hold for {ex['hold_seconds']} seconds, " + ("once" if ex["sets"] == 1 else f"{ex['sets']} times")
    sentences = [part[:1].upper() + part[1:] for part in (amount, ex["frequency"].strip().rstrip(".")) if part]
    return " ".join(f"{part}." for part in sentences)


def as_text(plan):
    """The plan as a clinical note (it goes on the record and into reports)."""
    lines = []
    if plan["goals"]:
        lines.append("Goals: " + "; ".join(plan["goals"]))
    lines.append(f"Plan: {plan['weeks']} weeks from {plan['start_date']}.")
    for n, ex in enumerate(plan["exercises"], 1):
        lines.append(f"{n}. {ex['name']}: {dose(ex)} For: {ex['purpose']}")
        if ex["progression"]:
            lines.append(f"   Progression: {ex['progression']}")
    if plan["review_dates"]:
        lines.append("Reviews: " + ", ".join(plan["review_dates"]))
    return "\n".join(lines)


def warnings(plan):
    """Wording in the plan that reads like a diagnosis (shown to the clinician, like elsewhere)."""
    claims = safety.check_output({k: plan[k] for k in ("goals", "exercises", "stop_signs", "clinician_notes")})
    return safety.warning_for(claims) if claims else None


# --- Drafting -----------------------------------------------------------------
def patient_context(patient, conditions, symptoms):
    """What the model is told about the patient: no name or identifiers."""
    from medassist.patients.db import age_on
    lines = [f"Patient: {patient['sex']}, {age_on(patient['birth_date'])} years."]
    active = [c["name"] for c in conditions if not c.get("resolved")]
    if active:
        lines.append("Active conditions on the record: " + "; ".join(active[:15]))
    if symptoms:
        lines.append("Recent symptoms on the record: " + "; ".join(
            f"{s['description']} ({s['recorded_at'][:10]})" for s in symptoms[:10]))
    return "\n".join(lines)


def draft_plan(findings, goals, equipment, weeks, context, *, think=False, temperature=0.3,
               num_ctx=config.DEFAULT_CONTEXT_WINDOW, start=None):
    """Ask the local model for a draft plan. Returns a plan dict for the clinician to edit."""
    have = sorted(set(equipment) | set(ALWAYS_AVAILABLE))
    message = (f"{context}\n\nClinician's findings:\n{findings.strip() or 'Not given.'}\n\n"
               f"Goals:\n{goals.strip() or 'Not given.'}\n\nEquipment the patient has: {', '.join(have)}\n"
               f"Plan length: {weeks} weeks\n\nCatalogue (id | name | region | equipment):\n{catalogue()}")
    try:
        response = llm.call_model(
            model=models.chat_model(),
            messages=[{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": message}],
            format=DraftPlan.model_json_schema(),
            options={"temperature": temperature, "num_ctx": num_ctx},
            think=think,
        )
    except llm.ModelError as e:
        raise PlanError(str(e)) from e
    try:
        draft = DraftPlan.model_validate_json(response["message"]["content"])
    except ValidationError as e:
        raise PlanError(f"The model returned an unexpected format: {e.error_count()} problem(s)") from e
    exercises = [normalise_exercise(e.model_dump()) for e in draft.exercises if e.name.strip()][:MAX_EXERCISES]
    review = [w for w in draft.review_weeks if 1 <= w <= weeks] or default_review_weeks(weeks)
    start = (start or date.today()).isoformat()
    return {"goals": _clean_list(draft.goals), "exercises": exercises,
            "stop_signs": _clean_list(draft.stop_signs) or list(DEFAULT_STOP_SIGNS), "weeks": weeks,
            "start_date": start, "review_dates": review_dates(start, review),
            "clinician_notes": _clean_list(draft.clinician_notes), "model": models.chat_model()}


def empty_plan(weeks=6, start=None):
    """A plan to build by hand from the library, without the model."""
    start = (start or date.today()).isoformat()
    return {"goals": [], "exercises": [], "stop_signs": list(DEFAULT_STOP_SIGNS), "weeks": weeks,
            "start_date": start, "review_dates": review_dates(start, default_review_weeks(weeks)),
            "clinician_notes": [], "model": ""}
