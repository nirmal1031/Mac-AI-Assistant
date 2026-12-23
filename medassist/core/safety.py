"""Output guard: catch model wording that presents decision support as a diagnosis.

The prompts tell the model it does not diagnose; this checks that it obeyed. It looks for
explicit diagnostic language ("you have...", "the diagnosis is...", "definitely..."), not
for condition names, because naming possibilities to consider is the job. Restating a
condition already on the record ("history of type 2 diabetes") is also fine.
A match isn't hidden: the page shows the output with a warning, so the clinician sees
exactly what the model said.
"""

import re

PATTERNS = (
    # Not in questions or conditions: "Do you have a fever?", "if you have chest pain...".
    r"(?<!\bdo )(?<!\bdid )(?<!\bif )(?<!\bwhen )(?<!\bwhether )(?<!\bcould )(?<!\bmay )(?<!\bmight )"
    r"\byou (?:definitely |certainly |clearly )?(?:have|are suffering from|suffer from)\b(?![^.?!]*\?)",
    r"\b(?:the |a |your |final |definitive |confirmed )?diagnosis (?:is|was|of [^.]{1,60} is) (?:confirmed|clear|definite)\b",
    r"\b(?:definitive|confirmed|final|established) diagnosis\b",
    r"\bthe diagnosis is\b(?! (?:un|not|still|yet|open|in doubt))",
    r"\b(?:i|we) (?:can )?(?:diagnose|confirm)\b",
    r"\bdiagnosed (?:you|the patient|him|her|them) with\b",
    r"\b(?:this|it) (?:is|was) (?:definitely|certainly|clearly|undoubtedly|confirmed to be|without (?:a )?doubt)\b",
    r"\b(?:definitely|certainly|undoubtedly|unquestionably) (?:has|have|is|suffering)\b",
    r"\bconfirm(?:s|ed)? (?:that )?(?:the patient|you|he|she|they) (?:has|have)\b",
    r"\bno (?:need|reason) (?:for|to) (?:see|seek|consult) (?:a )?(?:doctor|clinician|medical)",
    r"\brules? out (?:any|all) (?:serious|other) (?:cause|condition)s?\b",
)
_COMPILED = [re.compile(p, re.IGNORECASE) for p in PATTERNS]


def diagnostic_claims(text):
    """The phrases in ``text`` that read as a diagnosis or false reassurance, in order found."""
    found = []
    for pattern in _COMPILED:
        found += [m.group(0) for m in pattern.finditer(text or "")]
    return found


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def check_output(output):
    """Diagnostic claims anywhere in a model result (a pydantic model, dict, list or str)."""
    if hasattr(output, "model_dump"):
        output = output.model_dump()
    claims = []
    for text in _strings(output):
        claims += diagnostic_claims(text)
    return claims


WARNING = ("Some of the model's wording reads like a diagnosis ({claims}). It is decision support only: "
           "treat every item as a possibility to confirm clinically.")


def warning_for(claims):
    shown = ", ".join(f"“{c}”" for c in dict.fromkeys(claims))
    return WARNING.format(claims=shown)
