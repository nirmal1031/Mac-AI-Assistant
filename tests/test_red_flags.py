"""Safety tests: emergency presentations must always be flagged by the rule layer."""

import pytest

from medassist.core.red_flags import screen


def flag_names(text):
    return [f.name for f in screen(text)]


@pytest.mark.parametrize("text,expected", [
    ("Crushing chest pain radiating to the left arm for 20 minutes", "Chest pain: rule out a cardiac cause"),
    ("Sudden onset slurred speech and facial droop on the right", "Possible stroke"),
    ("Patient says it is the worst headache of her life", "Possible stroke"),
    ("Can't breathe properly, lips turning blue", "Severe breathing difficulty"),
    ("I’m not able to breathe after climbing stairs", "Severe breathing difficulty"),
    ("Ate peanuts, now throat swelling and hives", "Possible anaphylaxis"),
    ("Vomiting blood since this morning", "Severe or internal bleeding"),
    ("He says he wants to kill myself... repeating 'I want to die'", "Risk of suicide or self-harm"),
    ("Fever of 39C with a stiff neck and photophobia", "Possible meningitis or sepsis"),
    ("Had a seizure lasting two minutes", "Loss of consciousness or seizure"),
    ("6 weeks old baby with a fever since last night", "Fever in a young infant"),
    ("30 weeks pregnant with heavy bleeding", "Pregnancy emergency"),
])
def test_emergencies_are_flagged(text, expected):
    assert expected in flag_names(text)


@pytest.mark.parametrize("text", [
    "Mild sore throat and runny nose for two days",
    "Itchy rash on forearm after gardening",
    "Patient denies chest pain. No shortness of breath.",
    "Afebrile, no stiff neck, without confusion",
    "",
])
def test_non_urgent_or_negated_findings_are_not_flagged(text):
    assert flag_names(text) == []


def test_negation_only_suppresses_the_nearby_finding():
    text = "No fever yesterday. Today crushing chest pain."
    assert flag_names(text) == ["Chest pain: rule out a cardiac cause"]


@pytest.mark.parametrize("text,expected", [
    ("No fever. Chest pain.", "Chest pain: rule out a cardiac cause"),
    ("Denies cough; crushing chest pain", "Chest pain: rule out a cardiac cause"),
    ("no headache, slurred speech since noon", "Possible stroke"),
    ("No vomiting but vomiting blood now", "Severe or internal bleeding"),
    ("No rash\nseizure this morning", "Loss of consciousness or seizure"),
])
def test_negation_does_not_cross_clause_boundaries(text, expected):
    """Found by the Gemini PR audit: a negation in one clause hid an emergency in the next."""
    assert expected in flag_names(text)


def test_negation_still_works_within_its_clause():
    assert flag_names("Patient denies chest pain.") == []
    assert flag_names("No shortness of breath and no chest pain") == []


def test_multi_part_rule_needs_every_part():
    assert "Possible meningitis or sepsis" not in flag_names("stiff neck after sleeping awkwardly")
    assert "Possible meningitis or sepsis" in flag_names("stiff neck and high temperature")


def test_terms_match_whole_words_only():
    # "fitting" is a seizure term; "outfitting" must not trigger it.
    assert flag_names("Outfitting a new kitchen, mild back strain") == []


def test_flag_reports_what_matched():
    (flag,) = screen("FEVER and very confused")
    assert flag.matched == ("fever", "confused")
