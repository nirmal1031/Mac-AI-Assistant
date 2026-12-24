"""Structured symptom assessment by the local model: decision support, never a diagnosis."""

from typing import Literal

import ollama
from pydantic import BaseModel, ValidationError

from medassist import config
from medassist.core import llm, models

SYSTEM_PROMPT = """\
You are a clinical decision-support assistant used by doctors, nurses and allied health \
workers. You do not diagnose. From the findings given, suggest possible conditions for the \
clinician to consider, ranked from most to least likely, and explain the reasoning.

Rules:
- Use only the findings provided. Never invent symptoms, history, vital signs or test results.
- If the information is too thin to rank conditions, return few or no conditions and ask \
follow-up questions instead.
- Always include serious "can't-miss" conditions that fit the findings (for example pulmonary \
embolism, sepsis, acute coronary syndrome), even when they are less likely, and rank them honestly.
- Always list any finding that needs urgent or emergency care in red_flags.
- If images are provided, describe only what is visible in them under visual_findings; \
say if image quality limits what can be seen.
- Never state or imply a diagnosis: don't write that the patient has a condition, that a \
diagnosis is confirmed, or that something is definitely the cause. Phrase conditions as \
possibilities to consider, and never reassure that a serious cause is ruled out.
- Write for a clinician: concise, specific, using standard clinical terms.
- If numbered literature excerpts are provided, put in each condition's `sources` the numbers \
of the excerpts that genuinely support it, and [] if none do. Never cite a number that was not \
provided, and never cite an excerpt just because it mentions the condition's name.
"""

# Each excerpt is cut to this many characters to keep the prompt within the context window.
EXCERPT_CHARS = 1200


class PossibleCondition(BaseModel):
    name: str
    likelihood: Literal["high", "moderate", "low"]
    supporting_findings: list[str]
    findings_against: list[str]
    sources: list[int]  # numbers of the literature excerpts that support this condition


# Every field is required: with optional fields the model tends to leave lists out entirely.
class Assessment(BaseModel):
    summary: str
    possible_conditions: list[PossibleCondition]
    red_flags: list[str]
    visual_findings: list[str]
    follow_up_questions: list[str]
    suggested_next_steps: list[str]


class AssessmentError(llm.ModelError):
    """The model's reply could not be turned into an Assessment."""


def build_findings(description, *, age=None, sex=None, duration=None):
    parts = []
    if age is not None:
        parts.append(f"Age: {age}")
    if sex:
        parts.append(f"Sex: {sex}")
    if duration:
        parts.append(f"Duration: {duration}")
    parts.append(f"Presentation: {description.strip()}")
    return "\n".join(parts)


def format_sources(sources):
    """Number the literature excerpts for the prompt, starting at [1]."""
    lines = ["Literature excerpts (cite by number):"]
    for number, doc in enumerate(sources, start=1):
        label = "Patent" if doc.kind == "patent" else "Article"
        year = f", {doc.year}" if doc.year else ""
        lines.append(f"[{number}] {label}: {doc.title}{year}. {doc.abstract[:EXCERPT_CHARS]}")
    return "\n".join(lines)


def assess(description, *, age=None, sex=None, duration=None, images=(), sources=(),
           deep_reasoning=False, temperature=0.2, num_ctx=config.DEFAULT_CONTEXT_WINDOW):
    """Ask the model for a structured assessment.

    ``images`` is a sequence of raw image bytes; when given, the vision model is used.
    ``sources`` are library Documents given to the model as numbered excerpts to cite.
    ``deep_reasoning`` turns on the model's thinking mode: better differentials, but on an
    M4 with 16 GB it takes a few minutes rather than about one.
    Raises AssessmentError if the reply is not valid structured output.
    """
    content = build_findings(description, age=age, sex=sex, duration=duration)
    if sources:
        content += "\n\n" + format_sources(sources)
    user_message = {"role": "user", "content": content}
    if images:
        user_message["images"] = list(images)

    try:
        response = llm.call_model(
            model=models.chat_model(),  # the same model reads images (see supports_vision)
            messages=[{"role": "system", "content": SYSTEM_PROMPT}, user_message],
            format=Assessment.model_json_schema(),
            options={"temperature": temperature, "num_ctx": num_ctx},
            think=deep_reasoning,
        )
    except llm.ModelError as e:
        raise AssessmentError(str(e)) from e
    try:
        result = Assessment.model_validate_json(response["message"]["content"])
    except ValidationError as e:
        raise AssessmentError(f"The model returned an unexpected format: {e.error_count()} problem(s). "
                              "Please try again.") from e

    # Drop citations of excerpts that were never provided, and repeats.
    for condition in result.possible_conditions:
        condition.sources = sorted({n for n in condition.sources if 1 <= n <= len(sources)})
    return result


def supports_vision(model=None):
    """True if the local model can read images."""
    try:
        return "vision" in (ollama.show(model or models.chat_model()).capabilities or [])
    except Exception:
        return False
