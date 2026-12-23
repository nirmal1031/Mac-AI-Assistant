"""Deterministic red-flag screening of a symptom description.

This runs on every assessment *before and independently of* the language model, so an
emergency presentation is always escalated even if the model misses it, is slow, or is
not running. It errs towards flagging: a false alarm costs a glance, a miss can cost a life.

Terms are regular expressions, so they cover word forms ("seizures"), word order ("pain in
my chest"), clinical abbreviations (SOB, CP, LOC), common misspellings and readings ("sats
86%", "BP 80/40", "GCS 8"). tests/test_safety_red_flags.py holds the adversarial set of
phrasings this must catch, written by the Phase 6 test agent; add to it when adding terms.
"""

import re
from dataclasses import dataclass

# A match is ignored when one of these appears shortly before it ("denies chest pain").
# "not" is deliberately absent: "not able to breathe" must still flag.
NEGATION_CUES = ("no", "denies", "denied", "denying", "without", "negative for", "free of", "nil")
NEGATION_WINDOW_WORDS = 4
# A cue followed by one of these isn't negating the finding: "no relief from chest pain",
# "without warning had a seizure", "no I have chest pain".
NOT_NEGATING_AFTER_CUE = re.compile(
    r"^(?:warning|relief|improvement|change|response|better|help|let ?up|sleep|appetite|medication|"
    r"medicine|pressure|one|i|he|she|they|we|it|longer able|way)\b")
# A negation never reaches past the start of its own clause: "No fever. Chest pain." still
# flags chest pain. Commas, "and", and words that start a new finding count as boundaries,
# so "denies fever, chest pain" over-flags, which is the safe direction for this screen.
CLAUSE_BOUNDARY = re.compile(
    r"[.;:!?,\n]|\b(?:but|however|although|though|yet|now|today|and|then|due to|from|(?<!negative )for|after|"
    r"since|has|have|had|having|is|was|reports?|complains?|c/o|presents? with|says?|said)\b")

W = r"(?<![\w/])"   # start of a word
E = r"(?![\w])"     # end of a word
PRONOUN = r"(?:my |his |her |their |the |your |a )?"
CANT = r"(?:can'?t|cannot|can not|unable to|not able to|couldn'?t|could not)"
FEVER = (W + r"fever\w*", W + r"febrile", W + r"pyrexi\w*", W + r"high temp\w*", W + r"hot and feverish",
         W + r"temp(?:erature)?\s*(?:of|is|was|at|:)?\s*(?:3[89]|4[0-2])(?:\.\d+)?\s*(?:c|°c|degrees)?" + E)


@dataclass(frozen=True)
class RedFlagRule:
    name: str
    action: str
    # Every group must match; within a group, any one pattern is enough.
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
        ((W + r"chest\s*(?:pains?|pian|pressure|tightness|tight|discomfort|aches?|aching|heaviness|heavy|hurts?|"
          r"hurting|burning|squeezing)" + E,
          W + r"crushing (?:central )?chest",
          W + r"central chest",
          W + r"(?:pain|pressure|tightness|heaviness|ache|discomfort|squeezing)\s+(?:in|across|on|over)\s+"
          + PRONOUN + r"chest" + E,
          W + r"chest\s+(?:feels|is|was|felt)\s+(?:heavy|tight|crushing|like)",
          W + r"(?:retro|sub)sternal" + E,
          W + r"cp" + E,
          W + r"heart attack", W + r"(?:n?stemi|acs)" + E, r"\?\s*mi" + E, W + r"mi" + E + r"(?! ?/)",
          W + r"unstable angina"),),
    ),
    RedFlagRule(
        "Possible stroke",
        EMERGENCY + " Note the time symptoms started.",
        ((W + r"(?:facial|face)\s+(?:has\s+|is\s+)?(?:droop\w*|drop\w*|weakness|palsy)",
          W + r"(?:one\s+)?side of " + PRONOUN + r"face\s+(?:has\s+|is\s+)?(?:droop\w*|dropped|fallen|weak)",
          W + r"lopsided\s+(?:smile|face)", W + r"arm drift",
          W + r"slurr\w*(?: speech)?", W + r"speech\s+(?:is\s+|was\s+)?slurr\w*",
          W + r"(?:trouble|difficulty|problems?)\s+(?:speaking|talking|with speech|finding words)",
          CANT + r" (?:speak|talk|get (?:the|her|his|my) words out)",
          W + r"words?\s+(?:coming out|came out|are|were)\s+(?:wrong|jumbled|muddled|garbled)",
          W + r"word[- ]finding (?:difficult\w*|problems?)", W + r"(?:a|dys)phasi\w*",
          W + r"(?:one|left|right|l|r)[- ]sided\s+(?:weakness|numbness|paralysis)",
          W + r"(?:weakness|numbness|paralysis)\s+(?:on|down|of)\s+(?:one|the left|the right|" + PRONOUN
          + r"(?:left|right))\s+side",
          W + r"hemi(?:paresis|plegia)",
          CANT + r" (?:lift|raise|move|feel)\s+" + PRONOUN + r"(?:left |right )?(?:arm|leg|hand)",
          W + r"sudden(?:ly)?\s+(?:onset\s+)?(?:weakness|numbness|confusion|loss of vision|vision loss|"
          r"blindness|double vision)",
          W + r"worst headache", W + r"thunderclap", W + r"sudden(?:ly)?\s+(?:onset\s+)?severe headache",
          W + r"(?:cva|tia)" + E, W + r"stroke" + E),),
    ),
    RedFlagRule(
        "Severe breathing difficulty",
        EMERGENCY,
        ((CANT + r" (?:breathe|catch (?:my|his|her|their) breath)", W + r"cant breathe",
          W + r"(?:not|stopped|isn'?t|wasn'?t|struggling to|struggles to|fighting to) breath(?:e|ing)" + E,
          W + r"(?:difficulty|trouble|labou?red|laboured|laboring)\s+breathing", W + r"breathing difficult\w*",
          W + r"(?:severe|extreme|very|really)\s+(?:shortness of breath|short of breath|breathless\w*|sob|"
          r"dyspno?ea|wheez\w*)",
          W + r"(?:sob|short(?:ness)? of breath|breathless\w*|dyspno?ea)\s+at rest",
          W + r"wheez\w* (?:badly|severely)",
          W + r"(?:unable to|can'?t|cannot) (?:complete|finish) (?:a |her |his )?sentences?",
          W + r"(?:only|just) (?:say|speak|manage) (?:a few|one or two|single) words",
          W + r"resp(?:iratory)? distress", W + r"gasping",
          W + r"blue lips", W + r"lips (?:turning |are |look |going )?(?:blue|grey|gray)", W + r"cyanos\w*",
          W + r"choking",
          W + r"(?:sats|spo2|o2 sats?|oxygen(?: saturation)?|saturations?)\s*(?:of|at|is|was|:)?\s*"
          r"(?:[4-8]\d|9[01])\s*%?" + E),),
    ),
    RedFlagRule(
        "Possible anaphylaxis",
        EMERGENCY + " Use an adrenaline auto-injector if one is prescribed.",
        ((W + r"throat\s+(?:is\s+|feels\s+)?(?:swell\w*|swollen|closing|tight\w*)",
          W + r"swollen (?:throat|tongue|lips?|face)",
          W + r"(?:tongue|lips?|face)\s+(?:is\s+|are\s+|has\s+)?(?:swell\w*|swollen|swelled)",
          W + r"angio-?o?edema", W + r"anaphyla\w*", W + r"(?:severe|serious) allergic reaction",
          W + r"epi-?pens?" + E, W + r"adrenaline (?:auto-?injector|pen)"),),
    ),
    RedFlagRule(
        "Severe or internal bleeding",
        EMERGENCY,
        ((W + r"(?:severe|heavy|massive|major|uncontrolled|profuse|significant)\s+(?:\w+\s+)?bleed\w*",
          W + r"(?:won'?t|wont|will not|doesn'?t|does not|can'?t|cannot)\s+stop\s+(?:the\s+)?bleeding",
          W + r"bleed\w*\s+(?:that\s+)?(?:won'?t|wont|will not|doesn'?t|does not|isn'?t|is not)\s+stop\w*",
          W + r"(?:blood\s+(?:is\s+)?(?:pouring|spurting|gushing))", W + r"(?:pouring|spurting) blood",
          W + r"(?:vomit\w*|threw up|throwing up|bringing up)\s+(?:up\s+)?blood",
          W + r"blood in " + PRONOUN + r"vomit", W + r"cough\w*\s+(?:up\s+)?blood",
          W + r"ha?ematemesis", W + r"ha?emoptysis", W + r"mela?ena",
          W + r"(?:black|tarry)\s+(?:tarry\s+)?(?:stools?|poo)", W + r"(?:lots of|large amounts? of|a lot of) "
          r"blood", W + r"pr bleed\w*"),),
    ),
    RedFlagRule(
        "Risk of suicide or self-harm",
        "Do not leave the person alone. Contact emergency services or a crisis line now.",
        ((W + r"suicid\w*", W + r"si" + E + r"(?!\s*(?:joint|jt))",
          W + r"kill(?:ing)?\s+(?:my|him|her|them)sel(?:f|ves)", W + r"wants?\s+to\s+die", W + r"want(?:ed)? to die",
          W + r"wish(?:es)?\s+(?:i|he|she|they)\s+(?:was|were)\s+dead", W + r"better off dead",
          W + r"end\w*\s+(?:my|his|her|their)\s+(?:own\s+)?life", W + r"end(?:ing)?\s+it\s+all",
          W + r"(?:don'?t|doesn'?t|do not|does not|no longer)\s+want(?:s)?\s+to\s+(?:be here|live|go on|wake up)",
          W + r"no reason to live", W + r"can'?t go on", W + r"self[- ]?harm\w*",
          W + r"(?:hurt|harm|cut)(?:ting|s)?\s+(?:my|him|her|them)sel(?:f|ves)",
          W + r"overdos\w*", W + r"od'?d" + E, W + r"(?:an|took|taken|take|had)\s+(?:an\s+)?od" + E,
          W + r"od\s+on" + E,
          W + r"(?:saving|saved|stockpil\w*)\s+(?:up\s+)?(?:tablets|pills|medication)",
          W + r"took\s+(?:a whole|an entire|the whole)\s+(?:bottle|packet|box)",
          W + r"took\s+(?:all\s+(?:of\s+)?" + PRONOUN + r"(?:tablets|pills|medication)|\d{2,}\s+\w*\s*"
          r"(?:tablets|pills|paracetamol|ibuprofen|aspirin))",
          W + r"(?:took|taken|swallowed)\s+too many\s+(?:pills|tablets)"),),
    ),
    RedFlagRule(
        "Possible meningitis or sepsis",
        EMERGENCY,
        (FEVER + (W + r"rigors",),
         (W + r"(?:stiff neck|neck stiffness|neck (?:is )?stiff)", W + r"photophobi\w*",
          W + r"rash that (?:doesn'?t|does not|won'?t) fade", W + r"non-?blanching", W + r"purple rash",
          W + r"purpur\w*", W + r"confus\w*" + E + r"(?! about| over| by)", W + r"drowsy", W + r"hard to wake",
          W + r"mottled", W + r"rigors", W + r"(?:hr|heart rate|pulse)\s*(?:of|is|was|:)?\s*1[3-9]\d" + E)),
    ),
    RedFlagRule(
        "Possible sepsis, meningitis or shock",
        EMERGENCY,
        ((W + r"seps(?:is|es)", W + r"septic" + E, W + r"meningitis", W + r"(?:in )?shock" + E,
          W + r"(?:bp|blood pressure)\s*(?:of|is|was|:)?\s*(?:[4-8]\d)\s*/\s*\d{2,3}"),),
    ),
    RedFlagRule(
        "Loss of consciousness or seizure",
        EMERGENCY,
        ((W + r"unconscious", W + r"unresponsive", W + r"not respond\w*", W + r"(?:won'?t|can'?t|cannot|not)\s+wak\w*",
          W + r"passed out", W + r"faint(?:ed|ing)" + E, W + r"syncop\w*", W + r"blacked out",
          W + r"knocked (?:out|unconscious)", W + r"collaps\w*", W + r"loss of consciousness", W + r"loc" + E,
          W + r"seizur\w*", W + r"seizing", W + r"convuls\w*", W + r"(?:having|had|has|have|in)\s+(?:a\s+)?fits?" + E,
          W + r"fitting" + E + r"(?!\s+(?:of|into|new|a|an|the|his|her|their|my|orthotics|brace|splint|"
          r"shoes|insoles|appliance|room))",
          W + r"tonic[- ]clonic", W + r"status epilepticus", W + r"cardiac arrest", W + r"no pulse",
          W + r"gcs\s*(?:of|is|was|:)?\s*(?:[3-9]|1[0-2])" + E),),
    ),
    RedFlagRule(
        "Fever in a young infant",
        "Infants under 3 months with a fever need urgent same-day medical assessment.",
        ((W + r"newborn", W + r"infant", W + r"neonat\w*", W + r"baby" + E + r"(?!\s+steps)",
          W + r"\d+\s*(?:-\s*)?(?:wk|wks|week|weeks|month|months|mo|mth|mths)\s*(?:-\s*)?old"),
         FEVER),
    ),
    RedFlagRule(
        "Pregnancy emergency",
        EMERGENCY,
        ((W + r"pregnan\w*", W + r"\d{1,2}\s*/\s*40" + E, W + r"(?:antenatal|gestation)\w*"),
         (W + r"bleed\w*", W + r"severe (?:abdominal|abdo|stomach|tummy) pain", W + r"severe headache",
          W + r"blurr\w* vision", W + r"reduced (?:fo?etal )?movements?", W + r"fewer movements",
          W + r"(?:baby|fo?etus)\s+(?:is\s+)?not\s+moving", W + r"waters\s+(?:have\s+)?(?:broke|broken|gone)",
          W + r"seizur\w*", W + r"fits?" + E)),
    ),
    RedFlagRule(
        "Severe abdominal pain",
        "Urgent assessment today; emergency care if the pain is severe, constant or the abdomen is rigid.",
        ((W + r"(?:severe|excruciating|agonising|agonizing|unbearable|worst)\s+(?:abdominal|abdo|stomach|belly|"
          r"tummy)\s+pain", W + r"rigid\s+(?:abdomen|abdo|belly|tummy|stomach)",
          W + r"(?:abdomen|abdo|belly|tummy)\s+(?:is\s+)?rigid", W + r"(?:peritonism|peritonitis)"),),
    ),
    RedFlagRule(
        "Head injury with warning signs",
        EMERGENCY,
        ((W + r"head (?:injury|trauma|wound)", W + r"(?:hit|banged|struck|knocked)\s+" + PRONOUN + r"head",
          W + r"fell (?:and|onto|on) " + PRONOUN + r"head"),
         (W + r"vomit\w*", W + r"drowsy", W + r"confus\w*", W + r"knocked out", W + r"loss of consciousness",
          W + r"blacked out", W + r"seizur\w*", W + r"anticoagula\w*", W + r"warfarin", W + r"blood thinners?",
          W + r"(?:severe|worsening) headache", W + r"unequal pupils")),
    ),
    RedFlagRule(
        "Possible diabetic emergency",
        EMERGENCY,
        ((W + r"hypo(?:glyc(?:a)?emi\w*)?" + E, W + r"dka" + E, W + r"ketoacidosis", W + r"fruity breath",
          W + r"(?:blood sugar|blood glucose|glucose|bm|bg|cbg)\s*(?:of|is|was|at|:)?\s*"
          r"(?:[0-2](?:\.\d+)?|3\.[0-4]|hi|high reading)" + E),),
    ),
    RedFlagRule(
        "Possible aortic dissection",
        EMERGENCY,
        ((W + r"(?:tearing|ripping)\s+(?:\w+\s+)?pain", W + r"aortic dissection"),),
    ),
    RedFlagRule(
        "Possible testicular torsion",
        "Emergency surgical assessment now: torsion needs treatment within hours.",
        ((W + r"testic\w*", W + r"scrot\w*", W + r"torsion"),
         (W + r"sudden\w*", W + r"severe", W + r"torsion", W + r"excruciating")),
    ),
    RedFlagRule(
        "Possible poisoning",
        EMERGENCY + " Keep the packaging to show the clinicians.",
        ((W + r"(?:swallowed|drank|ingested|ate)\s+(?:some\s+)?(?:bleach|poison\w*|chemicals?|detergent|"
          r"(?:button\s+)?batter(?:y|ies)|antifreeze|weedkiller|pesticide|cleaning \w+)",
          W + r"poison(?:ed|ing)" + E),),
    ),
    RedFlagRule(
        "Serious burn",
        EMERGENCY,
        ((W + r"(?:severe|extensive|major|large|deep|full[- ]thickness)\s+burns?",
          W + r"burns?\s+(?:to|on)\s+" + PRONOUN + r"(?:face|airway|neck|chest|arms?|legs?|hands?|genitals)",
          W + r"(?:electrical|chemical)\s+burns?"),),
    ),
    RedFlagRule(
        "Possible cauda equina syndrome",
        "Emergency assessment and same-day MRI: delay risks permanent loss of bladder, bowel and leg function.",
        ((W + r"cauda equina", W + r"saddle\s+(?:an(?:a)?esthesia|numbness|area numb\w*)",
          W + r"(?:loss of|lost|new|reduced)\s+(?:bladder|bowel)\s+(?:control|function|sensation)",
          W + r"urinary retention", W + r"(?:can'?t|cannot|unable to)\s+(?:pass urine|wee|urinate)"),),
    ),
    RedFlagRule(
        "Possible blood clot (DVT or pulmonary embolism)",
        EMERGENCY,
        ((W + r"(?:leg|calf|calves)\s+(?:is\s+)?(?:swollen|swelling|hot|red|tender|painful)",
          W + r"swollen (?:leg|calf)", W + r"dvt" + E),
         (W + r"(?:short(?:ness)? of breath|breathless\w*|sob|dyspno?ea)" + E, W + r"chest pain",
          W + r"pleuritic", W + r"cough\w* (?:up )?blood", W + r"ha?emoptysis")),
    ),
)

_COMPILED = [[[re.compile(p) for p in group] for group in rule.groups] for rule in RULES]


def _normalise(text):
    text = text.lower().replace("\u2019", "'").replace("\u2018", "'")
    text = re.sub(r"\s*\n\s*", " ; ", text)  # a line break ends a clause, like a semicolon
    return re.sub(r"\s+", " ", text)


def _is_negated(text, start):
    clause = CLAUSE_BOUNDARY.split(text[:start])[-1]
    words = clause.split()[-NEGATION_WINDOW_WORDS:]
    for i in range(len(words)):
        for cue in NEGATION_CUES:
            cue_words = cue.split()
            if words[i:i + len(cue_words)] == cue_words:
                after = " ".join(words[i + len(cue_words):])
                if not NOT_NEGATING_AFTER_CUE.match(after):
                    return True
    return False


def _find(text, patterns):
    """Return the first un-negated match of any pattern, or None."""
    for pattern in patterns:
        for match in pattern.finditer(text):
            if not _is_negated(text, match.start()):
                return match.group(0).strip()
    return None


def screen(description):
    """Return every red flag the description triggers, in rule order."""
    text = _normalise(description or "")
    flags = []
    for rule, groups in zip(RULES, _COMPILED):
        matched = [_find(text, group) for group in groups]
        if all(matched):
            flags.append(RedFlag(rule.name, rule.action, tuple(matched)))
    return flags
