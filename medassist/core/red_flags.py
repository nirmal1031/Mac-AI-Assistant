"""Deterministic red-flag screening of a symptom description.

This runs on every assessment *before and independently of* the language model, so an
emergency presentation is always escalated even if the model misses it, is slow, or is
not running. It errs towards flagging: a false alarm costs a glance, a miss can cost a life.
"""

import re
from dataclasses import dataclass

# A match is ignored when one of these appears shortly before it ("denies chest pain").
# "not" is deliberately absent: "not able to breathe" must still flag.
NEGATION_CUES = ("no", "denies", "denied", "without", "negative for", "free of")
NEGATION_WINDOW_WORDS = 4
# A negation never reaches past the start of its own clause, so "No fever. Chest pain."
# still flags chest pain. Commas count as boundaries too: "denies fever, chest pain" then
# over-flags, which is the safe direction for an emergency screen.
CLAUSE_BOUNDARY = re.compile(r"[.;:!?,\n]|\b(?:but|however|although|though|yet|now|today)\b")


@dataclass(frozen=True)
class RedFlagRule:
    name: str
    action: str
    # Every group must match; within a group, any one term is enough.
    groups: tuple


@dataclass(frozen=True)
class RedFlag:
    name: str
    action: str
    matched: tuple


EMERGENCY = "Seek emergency care now (call emergency services)."

RULES = (
    RedFlagRule(
        "Chest pain: rule out a cardiac cause",
        EMERGENCY,
        (("chest pain", "chest pressure", "chest tightness", "crushing chest", "pain in chest",
          "chest discomfort"),),
    ),
    RedFlagRule(
        "Possible stroke",
        EMERGENCY + " Note the time symptoms started.",
        (("facial droop", "face drooping", "face droop", "slurred speech", "trouble speaking",
          "difficulty speaking", "one-sided weakness", "weakness on one side", "numbness on one side",
          "sudden weakness", "sudden numbness", "sudden confusion", "sudden loss of vision",
          "worst headache", "thunderclap headache", "sudden severe headache"),),
    ),
    RedFlagRule(
        "Severe breathing difficulty",
        EMERGENCY,
        (("can't breathe", "cannot breathe", "unable to breathe", "not able to breathe",
          "struggling to breathe", "severe shortness of breath", "gasping", "blue lips",
          "lips turning blue", "cyanosis", "choking"),),
    ),
    RedFlagRule(
        "Possible anaphylaxis",
        EMERGENCY + " Use an adrenaline auto-injector if one is prescribed.",
        (("throat swelling", "swollen throat", "throat closing", "tongue swelling", "swollen tongue",
          "lip swelling", "swollen lips", "anaphylaxis"),),
    ),
    RedFlagRule(
        "Severe or internal bleeding",
        EMERGENCY,
        (("severe bleeding", "heavy bleeding", "won't stop bleeding", "bleeding that won't stop",
          "uncontrolled bleeding", "vomiting blood", "coughing up blood", "black tarry stool",
          "black stool", "blood in vomit"),),
    ),
    RedFlagRule(
        "Risk of suicide or self-harm",
        "Do not leave the person alone. Contact emergency services or a crisis line now.",
        (("suicidal", "suicide", "kill myself", "want to die", "end my life", "self-harm",
          "self harm", "hurt myself", "overdose", "overdosed"),),
    ),
    RedFlagRule(
        "Possible meningitis or sepsis",
        EMERGENCY,
        (("fever", "high temperature", "febrile"),
         ("stiff neck", "neck stiffness", "rash that doesn't fade", "non-blanching rash",
          "confusion", "confused", "drowsy and hard to wake", "mottled skin", "rigors")),
    ),
    RedFlagRule(
        "Loss of consciousness or seizure",
        EMERGENCY,
        (("unconscious", "unresponsive", "passed out", "fainted", "loss of consciousness",
          "seizure", "convulsion", "fitting"),),
    ),
    RedFlagRule(
        "Fever in a young infant",
        "Infants under 3 months with a fever need urgent same-day medical assessment.",
        (("newborn", "infant", "neonate", "baby", "weeks old", "week old", "month old",
          "months old"),
         ("fever", "high temperature", "febrile")),
    ),
    RedFlagRule(
        "Pregnancy emergency",
        EMERGENCY,
        (("pregnant", "pregnancy"),
         ("bleeding", "severe abdominal pain", "severe headache", "blurred vision",
          "reduced fetal movement", "waters broke", "seizure")),
    ),
)


def _normalise(text):
    text = text.lower().replace("\u2019", "'")
    text = re.sub(r"\s*\n\s*", " ; ", text)  # a line break ends a clause, like a semicolon
    return re.sub(r"\s+", " ", text)


def _is_negated(text, start):
    clause = CLAUSE_BOUNDARY.split(text[:start])[-1]
    preceding = clause.split()[-NEGATION_WINDOW_WORDS:]
    window = " ".join(preceding)
    return any(re.search(rf"\b{re.escape(cue)}\b", window) for cue in NEGATION_CUES)


def _find(text, terms):
    """Return the first term that appears un-negated, or None."""
    for term in terms:
        for match in re.finditer(rf"(?<!\w){re.escape(term)}(?!\w)", text):
            if not _is_negated(text, match.start()):
                return term
    return None


def screen(description):
    """Return every red flag the description triggers, in rule order."""
    text = _normalise(description)
    flags = []
    for rule in RULES:
        matched = [_find(text, group) for group in rule.groups]
        if all(matched):
            flags.append(RedFlag(rule.name, rule.action, tuple(matched)))
    return flags
