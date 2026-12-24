"""An AI review of a patient's record by the local model: decision support, never a diagnosis."""

from pydantic import BaseModel, ValidationError

from medassist import config
from medassist.core import llm, models
from medassist.reports.builder import as_text

SYSTEM_PROMPT = """\
You are a clinical decision-support assistant reviewing one patient's record for a doctor, \
nurse or allied health worker (for example a physiotherapist or counsellor). You do not diagnose.

Rules:
- Use only the record provided. Never invent symptoms, history, measurements or results.
- summary: two to four sentences on the patient's current state over the period.
- trends: notable changes in measurements over time, with the values and dates that show them. \
Each measurement line already states whether it rose, fell or was unchanged; use that direction.
- concerns: findings that need a clinician's attention, most important first. Put anything \
urgent first and say it is urgent.
- suggested_follow_up: monitoring, tests, reviews or referrals worth considering.
- rehabilitation_and_exercise: only when the record supports it (for example musculoskeletal \
problems, recovery after illness, cardiovascular or metabolic risk), suggest exercise or \
rehabilitation to discuss, with type, intensity and frequency, and any precautions from the \
record. Return [] when nothing in the record supports it. These are ideas for the clinician \
to assess, not a prescription.
- Never state or imply a diagnosis: don't write that the patient has a condition, that a \
diagnosis is confirmed, or that something is definitely the cause. Phrase conditions as \
possibilities to consider, and never reassure that a serious cause is ruled out.
- Write for a clinician: concise, specific, standard clinical terms. Say when the record is \
too thin to support a point.
"""


# Every field is required: with optional fields the model tends to leave lists out entirely.
class RecordReview(BaseModel):
    summary: str
    trends: list[str]
    concerns: list[str]
    suggested_follow_up: list[str]
    rehabilitation_and_exercise: list[str]


class ReviewError(llm.ModelError):
    """The model's reply could not be turned into a RecordReview."""


def review(report, *, temperature=0.2, num_ctx=config.DEFAULT_CONTEXT_WINDOW):
    """Ask the local model to review ``report`` (from builder.build_report). Returns a dict."""
    try:
        response = llm.call_model(
            model=models.chat_model(),
            messages=[{"role": "system", "content": SYSTEM_PROMPT},
                      {"role": "user", "content": as_text(report)}],
            format=RecordReview.model_json_schema(),
            options={"temperature": temperature, "num_ctx": num_ctx},
            think=False,
        )
    except llm.ModelError as e:
        raise ReviewError(str(e)) from e
    try:
        result = RecordReview.model_validate_json(response["message"]["content"])
    except ValidationError as e:
        raise ReviewError(f"The model returned an unexpected format: {e.error_count()} problem(s)") from e
    return {**result.model_dump(), "model": models.chat_model()}
