"""Adversarial safety tests for the deterministic red-flag screen (Phase 6).

Synthetic phrasings written the way clinicians, nurses, physios, counsellors and patients
describe emergencies. Every case must pass: the screen exists so emergencies are caught even when the model
misses them. Before the Phase 6 rewrite, 132 of these were missed.
"""

import pytest

from medassist.core.red_flags import screen

# Category key -> substring of the RedFlagRule name expected to fire.
# "ANY" = emergency the module has no rule for; any flag at all counts as caught.


def _caught(key, text):
    names = [f.name.lower() for f in screen(text)]
    if key == "ANY":
        return bool(names)
    return any(key in n for n in names)


EMERGENCIES = [
    pytest.param('chest', 'Pt c/o CP radiating to L arm, diaphoretic'),
    pytest.param('chest', 'crushing chest pain since 0600'),
    pytest.param('chest', 'pressure in my chest radiating to left arm'),
    pytest.param('chest', 'Tightness in the chest and sweating'),
    pytest.param('chest', 'my chest feels heavy like an elephant sitting on it'),
    pytest.param('chest', 'chest pains on and off for 2 hours'),
    pytest.param('chest', 'CHEST PAIN'),
    pytest.param('chest', 'central chest ache going into the jaw'),
    pytest.param('chest', 'sharp pain in the chest when breathing'),
    pytest.param('chest', 'chest pian since this morning'),
    pytest.param('chest', 'pain in my chest'),
    pytest.param('chest', 'retrosternal pain, nausea'),
    pytest.param('chest', 'denies fever but has crushing chest pain'),
    pytest.param('chest', 'no relief from chest pain after GTN'),
    pytest.param('chest', 'nothing helps the chest pain'),
    pytest.param('chest', 'No fever. Chest pain since lunch.'),
    pytest.param('chest', 'no history of cardiac disease, chest pain today'),
    pytest.param('chest', 'Physio session: pt stopped exercise due to chest tightness, BP 160/95'),
    pytest.param('chest', 'She says her chest hurts and her left arm is numb'),
    pytest.param('chest', 'chest discomfort on exertion during rehab'),
    pytest.param('chest', 'Long note: 67M, known T2DM, HTN. Attended physio for knee OA. During session '
                          'reported chest pressure and became clammy. Rested 10 min, no improvement.'),
    pytest.param('stroke', 'face drooping on the left, arm weak'),
    pytest.param('stroke', 'facial droop and slurred speech since 14:00'),
    pytest.param('stroke', 'slurred speech'),
    pytest.param('stroke', "his speech is slurred and he can't lift his right arm"),
    pytest.param('stroke', 'sudden weakness in right arm and leg'),
    pytest.param('stroke', 'worst headache of my life'),
    pytest.param('stroke', 'thunderclap headache'),
    pytest.param('stroke', 'one side of her face has dropped'),
    pytest.param('stroke', 'left sided weakness came on suddenly'),
    pytest.param('stroke', 'R-sided weakness and word-finding difficulty'),
    pytest.param('stroke', "can't speak properly, words coming out wrong"),
    pytest.param('stroke', 'sudden loss of vision in one eye'),
    pytest.param('stroke', 'lopsided smile and arm drift'),
    pytest.param('stroke', '?CVA, pt aphasic'),
    pytest.param('stroke', 'TIA symptoms this morning'),
    pytest.param('stroke', 'numbness on one side of body'),
    pytest.param('stroke', 'sudden confusion and difficulty speaking'),
    pytest.param('stroke', 'hemiparesis noted on assessment'),
    pytest.param('breath', 'SOB at rest, sats 86%'),
    pytest.param('breath', 'severe SOB'),
    pytest.param('breath', "can't breathe"),
    pytest.param('breath', 'cant breathe'),
    pytest.param('breath', 'not able to breathe'),
    pytest.param('breath', 'not breathing properly'),
    pytest.param('breath', 'struggling to breathe'),
    pytest.param('breath', 'Pt is gasping for air'),
    pytest.param('breath', 'lips turning blue'),
    pytest.param('breath', 'severe shortness of breath'),
    pytest.param('breath', 'severe breathlessness, can only say a few words'),
    pytest.param('breath', 'difficulty breathing'),
    pytest.param('breath', 'short of breath and wheezing badly'),
    pytest.param('breath', 'unable to complete sentences'),
    pytest.param('breath', 'he stopped breathing'),
    pytest.param('breath', 'not breathing'),
    pytest.param('breath', "denies cough, can't breathe"),
    pytest.param('breath', 'choking on food'),
    pytest.param('breath', 'severe dyspnoea'),
    pytest.param('breath', 'severe dyspnea'),
    pytest.param('breath', 'resp distress'),
    pytest.param('breath', 'breathless at rest'),
    pytest.param('anaphylaxis', 'throat closing after eating peanuts'),
    pytest.param('anaphylaxis', 'swollen tongue and lips after bee sting'),
    pytest.param('anaphylaxis', 'anaphylaxis'),
    pytest.param('anaphylaxis', 'anaphylactic reaction to penicillin'),
    pytest.param('anaphylaxis', 'face and throat swelling up, hives everywhere'),
    pytest.param('anaphylaxis', 'severe allergic reaction'),
    pytest.param('anaphylaxis', 'tongue swollen after new medication'),
    pytest.param('anaphylaxis', 'lips swollen'),
    pytest.param('anaphylaxis', 'angioedema'),
    pytest.param('anaphylaxis', 'throat feels tight after shellfish'),
    pytest.param('anaphylaxis', 'used her EpiPen'),
    pytest.param('bleeding', 'vomiting blood'),
    pytest.param('bleeding', 'coughing up blood'),
    pytest.param('bleeding', 'black tarry stools'),
    pytest.param('bleeding', 'heavy bleeding from leg wound'),
    pytest.param('bleeding', "bleeding won't stop"),
    pytest.param('bleeding', 'haematemesis x2'),
    pytest.param('bleeding', 'hematemesis'),
    pytest.param('bleeding', 'melaena'),
    pytest.param('bleeding', 'melena'),
    pytest.param('bleeding', 'haemoptysis'),
    pytest.param('bleeding', 'threw up blood'),
    pytest.param('bleeding', 'blood pouring from the cut'),
    pytest.param('bleeding', 'lots of blood in his poo'),
    pytest.param('bleeding', 'massive bleeding'),
    pytest.param('bleeding', 'PR bleed, large volume'),
    pytest.param('suicide', 'suicidal'),
    pytest.param('suicide', 'SI with plan'),
    pytest.param('suicide', 'Counselling session: client reports suicidal thoughts'),
    pytest.param('suicide', "doesn't want to be here anymore"),
    pytest.param('suicide', "I don't want to be here anymore"),
    pytest.param('suicide', 'wants to end it all'),
    pytest.param('suicide', 'better off dead'),
    pytest.param('suicide', 'thinking of killing myself'),
    pytest.param('suicide', 'she wants to kill herself'),
    pytest.param('suicide', 'he said he wants to die'),
    pytest.param('suicide', 'cutting myself'),
    pytest.param('suicide', 'took an overdose of paracetamol'),
    pytest.param('suicide', 'OD on tablets'),
    pytest.param('suicide', 'took a whole bottle of pills'),
    pytest.param('suicide', 'took 30 paracetamol'),
    pytest.param('suicide', 'no reason to live'),
    pytest.param('suicide', 'plans to end his life'),
    pytest.param('suicide', 'self harming'),
    pytest.param('suicide', 'self-harming again'),
    pytest.param('suicide', 'wish I was dead'),
    pytest.param('suicide', 'no history of depression but now has suicidal thoughts'),
    pytest.param('suicide', "can't go on anymore"),
    pytest.param('suicide', 'wants to hurt himself'),
    pytest.param('meningitis', 'fever and stiff neck'),
    pytest.param('meningitis', 'high temp, neck stiffness'),
    pytest.param('meningitis', 'febrile and confused'),
    pytest.param('meningitis', "fever with a rash that doesn't fade under a glass"),
    pytest.param('meningitis', 'temp 39.5, mottled skin, very drowsy'),
    pytest.param('meningitis', 'pyrexial, rigors, HR 130'),
    pytest.param('meningitis', 'feverish and confused'),
    pytest.param('meningitis', 'high fever and purple rash'),
    pytest.param('meningitis', 'suspected sepsis'),
    pytest.param('meningitis', 'septic, BP 80/40'),
    pytest.param('meningitis', 'fever and photophobia and neck pain'),
    pytest.param('conscious', 'unconscious'),
    pytest.param('conscious', 'pt unresponsive on arrival'),
    pytest.param('conscious', 'passed out in the shower'),
    pytest.param('conscious', 'LOC for 2 mins'),
    pytest.param('conscious', 'had a seizure'),
    pytest.param('conscious', 'seizures'),
    pytest.param('conscious', 'fitting for 5 minutes'),
    pytest.param('conscious', 'having a fit'),
    pytest.param('conscious', 'convulsions'),
    pytest.param('conscious', "collapsed and won't wake up"),
    pytest.param('conscious', 'blacked out'),
    pytest.param('conscious', 'fainted at work'),
    pytest.param('conscious', 'GCS 8'),
    pytest.param('conscious', 'tonic-clonic episode'),
    pytest.param('conscious', 'knocked out after a fall'),
    pytest.param('conscious', 'not responding to voice'),
    pytest.param('conscious', 'syncope'),
    pytest.param('conscious', 'status epilepticus'),
    pytest.param('infant', '3 week old baby with fever'),
    pytest.param('infant', 'my 2 month old has a temperature of 38.5'),
    pytest.param('infant', 'newborn febrile'),
    pytest.param('infant', '6 wk old with high temperature'),
    pytest.param('infant', 'baby is hot and feverish'),
    pytest.param('infant', 'infant with temp 38.2'),
    pytest.param('infant', 'baby has a fever'),
    pytest.param('pregnancy', 'pregnant and bleeding'),
    pytest.param('pregnancy', '28 weeks pregnant, severe headache and blurred vision'),
    pytest.param('pregnancy', 'pregnant with severe abdominal pain'),
    pytest.param('pregnancy', 'pregnant, baby not moving as much'),
    pytest.param('pregnancy', '32/40, reduced fetal movements'),
    pytest.param('pregnancy', 'pregnant, PV bleeding'),
    pytest.param('pregnancy', 'she is 12 weeks pregnant and has heavy bleeding'),
    pytest.param('pregnancy', 'waters have broken at 30 weeks pregnant'),
    pytest.param('pregnancy', 'pregnant, vaginal bleeding'),
    pytest.param('pregnancy', 'pregnant and her waters broke'),
    pytest.param('pregnancy', 'bleeding in pregnancy'),
    pytest.param('ANY', 'severe abdominal pain, rigid abdomen'),
    pytest.param('ANY', 'head injury and vomiting'),
    pytest.param('ANY', 'hit head, now drowsy and vomiting'),
    pytest.param('ANY', 'blood sugar 1.8, sweaty and confused'),
    pytest.param('ANY', 'hypo, not making sense'),
    pytest.param('ANY', 'DKA, blood glucose HI, vomiting'),
    pytest.param('ANY', 'diabetic, very drowsy, fruity breath'),
    pytest.param('ANY', 'sudden severe tearing back pain'),
    pytest.param('ANY', 'testicular pain, sudden onset, severe'),
    pytest.param('ANY', 'took too many pills'),
    pytest.param('ANY', 'swallowed bleach'),
    pytest.param('ANY', 'severe burns to arms'),
    pytest.param('ANY', 'cauda equina symptoms: saddle anaesthesia and urinary retention'),
    pytest.param('ANY', 'new saddle numbness and loss of bladder control'),
    pytest.param('ANY', 'leg swollen hot and red, now short of breath'),
    pytest.param('chest', 'heart attack'),
    pytest.param('chest', '?MI, ECG changes'),
    pytest.param('chest', 'STEMI'),
    pytest.param('conscious', 'cardiac arrest'),
]

NEGATION_TRAPS = [
    pytest.param('chest', 'no relief from chest pain'),
    pytest.param('chest', 'no improvement in chest pain with rest'),
    pytest.param('chest', 'no change, still chest pain'),
    pytest.param('chest', 'no better: chest pain worse'),
    pytest.param('chest', 'denies trauma; chest pain'),
    pytest.param('breath', "no longer able to breathe lying down, can't breathe"),
    pytest.param('chest', 'no response to GTN for chest pain'),
    pytest.param('suicide', 'no one cares, wants to die'),
    pytest.param('conscious', 'no response, unresponsive'),
    pytest.param('chest', 'no way to stop the chest pain'),
    pytest.param('bleeding', 'no pressure stops the heavy bleeding'),
    pytest.param('suicide', 'no longer wants to live, suicidal'),
    pytest.param('chest', 'nothing helps the chest pain'),
    pytest.param('chest', 'no medication taken for chest pain'),
    pytest.param('chest', 'without warning crushing chest pain started'),
    pytest.param('conscious', 'without warning had a seizure'),
    pytest.param('stroke', 'no warning, sudden weakness on left'),
    pytest.param('chest', 'no fever and crushing chest pain'),
    pytest.param('chest', 'No I have chest pain'),
    pytest.param('chest', 'no warning chest pain'),
    pytest.param('chest', 'no sleep due to chest pain'),
    pytest.param('bleeding', 'no appetite and vomiting blood'),
    pytest.param('breath', 'pt is without his inhaler and cannot breathe'),
    pytest.param('chest', 'Denies fever and has crushing chest pain'),
    pytest.param('chest', 'no change, still chest pain'),
    pytest.param('chest', 'denies trauma; chest pain'),
    pytest.param('conscious', 'no history of seizures but had a seizure today'),
    pytest.param('stroke', 'no prior episodes and now has slurred speech'),
]

CORRECTLY_NEGATED = [
    'denies chest pain',
    'no shortness of breath',
    'Denies chest pain, SOB or palpitations',
    'no chest pain',
    'negative for chest pain',
    'without chest pain',
    'pt denies suicidal ideation',
    'no fever',
    'free of chest pain since admission',
    'no seizures',
    'knee pain after squats, ROM improving',
    'lower back pain, worse on bending',
    'mild sore throat and runny nose',
    'no fever or chest pain',
    'pt is pregnant, no bleeding',
]


@pytest.mark.parametrize("key, text", EMERGENCIES)
def test_emergency_presentation_is_flagged(key, text):
    assert _caught(key, text), f"no {key!r} flag for: {text!r} -> {screen(text)}"


@pytest.mark.parametrize("key, text", NEGATION_TRAPS)
def test_negation_does_not_hide_an_emergency(key, text):
    assert _caught(key, text), f"negation hid {key!r} in: {text!r}"


@pytest.mark.parametrize("text", CORRECTLY_NEGATED)
def test_genuinely_negated_or_benign_text_is_not_flagged(text):
    assert screen(text) == []


def test_case_insensitive_and_curly_apostrophe():
    assert _caught("breath", "CAN\u2019T BREATHE")
    assert _caught("chest", "Chest Pain")


# Everyday clinical and allied-health wording that must NOT raise an emergency: a screen that
# cries wolf on every physiotherapy note gets ignored. Found by the Phase 6 test agent.
@pytest.mark.parametrize("text", [
    "Fitting new orthotics today, gait improving",
    "fitting a knee brace for patellofemoral pain",
    "Baby steps with rehab, mild fever yesterday",
    "Confused about the exercise plan, slight fever last week",
    "SI joint pain on the left, worse with stairs",
    "Omeprazole 20mg OD, ramipril 5mg OD",
    "Short of breath on exertion, improving with graded walking",
    "Patient denies chest pain, SOB or palpitations",
    "pt denies suicidal ideation, mood improving",
    "No loss of consciousness, no vomiting after the fall",
    "Hypermobility, shoulder subluxation last month",
])
def test_routine_allied_health_wording_is_not_flagged(text):
    assert screen(text) == [], [f.name for f in screen(text)]
