"""Medicines to consider for the possible conditions from a Symptom Check: decision support.

For each possible condition, the local model names medicines commonly used to treat or relieve
it (generic names), what each does for that condition, and the cautions to check. It gives no
doses, strengths or frequencies, and any it writes anyway are removed: a dose from a 9B model's
memory can't be trusted, so the doctor checks dosing in a current formulary. The doctor decides
whether a condition is present at all; every list reads "if this condition is confirmed".
"""

import re
from typing import Literal

from pydantic import BaseModel, ValidationError

from medassist import config
from medassist.core import llm, models

ROLES = ("first-line", "alternative", "symptom relief", "add-on")
MAX_MEDICINES = 5

SYSTEM_PROMPT = """\
You are a clinical decision-support assistant for doctors and nurses. You do not diagnose or \
prescribe. A Symptom Check has listed possible conditions; the clinician decides which, if any, \
the patient has. For each condition, list medicines commonly used to treat or relieve it in \
current standard guidelines, so the clinician can consider them if that condition is confirmed.

Rules:
- condition: copy each condition's name exactly as given, in the same order.
- medicines: up to 5 per condition, most commonly used first. Use generic (international \
non-proprietary) names, never brand names. A drug class is fine when the choice within it \
depends on local guidelines (e.g. "a proton pump inhibitor").
- role: "first-line", "alternative", "symptom relief" or "add-on".
- purpose: one short phrase on what it does for this condition.
- cautions: the key contraindications, interactions or checks for this patient, using what the \
findings say (age, pregnancy, allergies, kidney or liver problems, current medicines). [] if none \
stand out.
- Never give doses, strengths, frequencies, routes with amounts, or durations.
- note: one sentence when medicines are not the main answer or must not be started from here, \
e.g. emergency treatment in hospital, specialist referral, antibiotics only after cultures, or \
no medicine needed. Otherwise "".
- Return medicines [] for a condition that is an emergency to be treated in hospital, and say so \
in note.
- general_cautions: points that apply to every option, from the findings (e.g. a stated allergy, \
pregnancy, kidney disease). [] if none.
- Never state or imply that the patient has a condition. Write "if confirmed" or "for this \
condition", never "for your infection".
"""


class MedicineOption(BaseModel):
    name: str
    role: Literal["first-line", "alternative", "symptom relief", "add-on"]
    purpose: str
    cautions: list[str]


class ConditionMedicines(BaseModel):
    condition: str
    medicines: list[MedicineOption]
    note: str


# Every field is required: with optional fields the model tends to leave lists out entirely.
class MedicineSuggestions(BaseModel):
    conditions: list[ConditionMedicines]
    general_cautions: list[str]


class MedicinesError(llm.ModelError):
    """The model's reply could not be turned into medicine suggestions."""


# --- Removing doses -------------------------------------------------------------
_NUMBER = r"\d+(?:[.,]\d+)?(?:\s*(?:-|–|to)\s*\d+(?:[.,]\d+)?)?"
_UNIT = r"(?:mg|mcg|µg|ug|micrograms?|milligrams?|grams?|g|ml|mL|millilitres?|units?|IU|iu|mmol|%)"
DOSE_PATTERNS = [re.compile(p, re.IGNORECASE) for p in (
    _NUMBER + r"\s*" + _UNIT + r"(?:\s*/\s*(?:kg|m2|m²|day|dose|hour|h|ml|mL))*(?![a-zA-Z])",          # 500 mg, 10 mg/kg/day
    r"\b(?:once|twice|three times|four times|1|2|3|4)\s+(?:a|per|each)\s+(?:day|daily|week)\b",  # twice a day
    r"\b(?:once|twice|three times|four times)\s+daily\b",
    r"\bevery\s+\d+\s*(?:-\s*\d+\s*)?(?:hours?|hrs?|h)\b",                                  # every 6 hours
    r"\bq\s?\d+\s?h\b",                                                                       # q6h
    r"\b(?:bd|bid|tds|tid|qds|qid|nocte|mane)\b",
    r"\bfor\s+\d+\s*(?:-\s*\d+\s*)?(?:days?|weeks?|months?)\b",                               # for 7 days
)]


def strip_doses(text):
    """``text`` without doses, strengths, frequencies or durations, and whether any were removed."""
    cleaned = text
    for pattern in DOSE_PATTERNS:
        cleaned = pattern.sub("", cleaned)
    if cleaned == text:
        return text, False
    # Tidy what's left: empty brackets, doubled spaces and stray punctuation.
    cleaned = re.sub(r"\(\s*[,;/]*\s*\)", "", cleaned)
    cleaned = re.sub(r"\s+([,;.)])", r"\1", cleaned)
    cleaned = re.sub(r"([,;(])\s*([,;)])", r"\1\2", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,;-")
    return cleaned, True


# --- Stated allergies (rule-based, never left to the model) ----------------------------
# Drug families: a stated allergy to the family, or to any member, marks every member. Names
# are matched as whole words in the suggested medicine's name.
DRUG_FAMILIES = {
    "penicillins": ("penicillin", "penicillins", "amoxicillin", "amoxycillin", "ampicillin", "flucloxacillin",
                    "cloxacillin", "dicloxacillin", "co-amoxiclav", "clavulanate", "piperacillin", "benzylpenicillin",
                    "phenoxymethylpenicillin", "pivmecillinam", "temocillin", "augmentin"),
    "cephalosporins": ("cephalosporin", "cephalosporins", "cefalexin", "cephalexin", "cefuroxime", "ceftriaxone",
                       "cefotaxime", "cefixime", "cefaclor", "cefazolin", "ceftazidime", "cefadroxil", "cefepime",
                       "cefpodoxime"),
    "sulfonamides": ("sulfa", "sulpha", "sulfonamide", "sulfonamides", "sulphonamide", "sulfamethoxazole",
                     "co-trimoxazole", "cotrimoxazole", "tmp-smx", "trimethoprim-sulfamethoxazole", "sulfasalazine",
                     "sulfadiazine"),
    "NSAIDs": ("nsaid", "nsaids", "aspirin", "ibuprofen", "naproxen", "diclofenac", "celecoxib", "etoricoxib",
               "ketorolac", "indomethacin", "indometacin", "mefenamic", "meloxicam", "ketoprofen"),
    "macrolides": ("macrolide", "macrolides", "azithromycin", "clarithromycin", "erythromycin"),
    "tetracyclines": ("tetracycline", "tetracyclines", "doxycycline", "minocycline", "lymecycline"),
    "fluoroquinolones": ("quinolone", "quinolones", "fluoroquinolone", "fluoroquinolones", "ciprofloxacin",
                         "levofloxacin", "moxifloxacin", "ofloxacin"),
    "opioids": ("opioid", "opioids", "opiate", "opiates", "codeine", "morphine", "tramadol", "oxycodone",
                "dihydrocodeine", "tapentadol", "fentanyl"),
}
# A stated allergy to the first family calls for care (not a ban) with the second.
CROSS_REACTIONS = {"penicillins": ("cephalosporins", "Some people with a penicillin allergy also react to "
                                   "cephalosporins: check what the reaction was.")}
_ALLERGY_CUE = re.compile(
    r"(?:allerg\w*|anaphyla\w*|hypersensitiv\w*|reaction|rash|intoleran\w*)(?:\s+(?:to|with|from)\s+|\s*:\s*)([a-z0-9/ ,\-]+)"
    r"|([a-z0-9\-]+)[\s\-]+(?:allergy|allergic|hypersensitivity|intolerance)", re.IGNORECASE)
_NO_ALLERGIES = re.compile(r"\b(?:nkda|nka|no known (?:drug )?allerg\w*|no (?:drug )?allerg\w*)\b", re.IGNORECASE)


def _words(text):
    return set(re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", (text or "").lower())) | \
        set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def stated_allergies(findings):
    """Drug families (and single drugs outside them) the findings say the patient is allergic to."""
    text = _NO_ALLERGIES.sub(" ", findings or "")
    mentioned = set()
    for match in _ALLERGY_CUE.finditer(text):
        # "allergic to X and Y, ..." up to the end of the clause.
        phrase = re.split(r"[.;\n]| but | takes | on ", match.group(1) or match.group(2) or "")[0]
        mentioned |= _words(phrase)
    families = {family for family, names in DRUG_FAMILIES.items() if mentioned & set(names)}
    return families


def allergy_warnings(findings, medicine_name):
    """(stop, caution) for a suggested medicine: a stated allergy it falls under, and a known
    cross-reaction to check. Either is "" when none applies."""
    families = stated_allergies(findings)
    names = _words(medicine_name)
    stop = next((f"Allergy or reaction to {family} stated in the findings." for family in sorted(families)
                 if names & set(DRUG_FAMILIES[family])), "")
    caution = ""
    if not stop:
        for family in families:
            other, text = CROSS_REACTIONS.get(family, (None, ""))
            if other and names & set(DRUG_FAMILIES[other]):
                caution = text
    return stop, caution


def _key(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


# --- Asking the model -------------------------------------------------------------
def suggest(findings, conditions, *, temperature=0.2, num_ctx=config.DEFAULT_CONTEXT_WINDOW):
    """Medicines to consider for each of ``conditions`` (the Symptom Check's possible conditions).

    ``findings`` is the presentation text the conditions came from (age, sex, duration and
    description). Returns {"conditions": [{"condition", "likelihood", "medicines", "note"}],
    "general_cautions": [...], "doses_removed": bool, "model": ...}, in the Symptom Check's
    order; conditions the model left out get no medicines and a note saying so.
    """
    listed = "\n".join(f"- {c.name} (likelihood: {c.likelihood})" for c in conditions)
    message = f"{findings}\n\nPossible conditions from the Symptom Check:\n{listed}"
    try:
        response = llm.call_model(
            model=models.chat_model(),
            messages=[{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": message}],
            format=MedicineSuggestions.model_json_schema(),
            options={"temperature": temperature, "num_ctx": num_ctx},
            think=False,
        )
    except llm.ModelError as e:
        raise MedicinesError(str(e)) from e
    try:
        reply = MedicineSuggestions.model_validate_json(response["message"]["content"])
    except ValidationError as e:
        raise MedicinesError(f"The model returned an unexpected format: {e.error_count()} problem(s). "
                             "Please try again.") from e

    removed = False

    def clean(text):
        nonlocal removed
        text, was = strip_doses(text.strip())
        removed = removed or was
        return text

    by_name = {_key(c.condition): c for c in reply.conditions}
    result = []
    for n, condition in enumerate(conditions):
        # Match by name; fall back to position when the model rephrased the name.
        found = by_name.get(_key(condition.name))
        if found is None and n < len(reply.conditions) and _key(reply.conditions[n].condition) not in \
                {_key(c.name) for c in conditions}:
            found = reply.conditions[n]
        medicines = []
        for option in (found.medicines if found else [])[:MAX_MEDICINES]:
            name = clean(option.name)
            if name:
                stop, caution = allergy_warnings(findings, name)
                medicines.append({"name": name, "role": option.role, "purpose": clean(option.purpose),
                                  "cautions": [c for c in (clean(x) for x in option.cautions) if c],
                                  "allergy": stop, "cross_reaction": caution})
        # Anything the patient is stated to be allergic to goes last, flagged.
        medicines.sort(key=lambda m: bool(m["allergy"]))
        note = clean(found.note) if found else "No suggestions were returned for this condition."
        result.append({"condition": condition.name, "likelihood": condition.likelihood,
                       "medicines": medicines, "note": note})
    general = [c for c in (clean(x) for x in reply.general_cautions) if c]
    return {"conditions": result, "general_cautions": general, "doses_removed": removed,
            "allergies": sorted(stated_allergies(findings)), "model": models.chat_model()}
