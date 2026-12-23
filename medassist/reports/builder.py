"""Gather one patient's record over a period into a report: plain, JSON-ready data.

The same report feeds the on-screen preview, the PDF and the copy saved on the record, so
what a clinician previews is exactly what gets exported and kept.
"""

import calendar
import json
from datetime import date, datetime, timezone

from medassist.patients.db import age_on

# Shown first, in this order, when present; other measurements follow alphabetically.
KEY_VITALS = ("Systolic blood pressure", "Diastolic blood pressure", "Heart rate", "Respiratory rate",
              "Body temperature", "Oxygen saturation", "Body weight", "Body mass index",
              "Pain severity (0-10)", "Blood glucose", "Hemoglobin A1c", "Total cholesterol")


# UCUM unit codes (as Synthea and lab systems store them) -> how clinicians write them.
UNITS = {"mm[Hg]": "mmHg", "Cel": "°C", "{score}": "", "kg/m2": "kg/m²", "/min": "/min", "%": "%",
         "[degF]": "°F", "{breaths}/min": "/min", "{beats}/min": "/min"}


def months_before(day, months):
    """The same day ``months`` calendar months earlier (clamped to the month's last day)."""
    total = day.year * 12 + day.month - 1 - months
    year, month = divmod(total, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def friendly_unit(unit):
    return UNITS.get(unit, unit or "")


def _day(value):
    return str(value or "")[:10]


def _vital_order(name):
    return (KEY_VITALS.index(name), "") if name in KEY_VITALS else (len(KEY_VITALS), name)


def _trend(name, rows):
    rows = sorted(rows, key=lambda o: o["recorded_at"])
    values = [o["value"] for o in rows]
    return {
        "name": name,
        "unit": friendly_unit(rows[-1]["unit"]),
        "count": len(rows),
        "latest": values[-1],
        "latest_at": _day(rows[-1]["recorded_at"]),
        "first": values[0],
        "first_at": _day(rows[0]["recorded_at"]),
        "change": round(values[-1] - values[0], 2),
        "min": min(values),
        "max": max(values),
        "series": [[_day(o["recorded_at"]), o["value"]] for o in rows],
    }


def _assessment(item):
    result = json.loads(item["result_json"])
    assessed = result.get("assessment") or {}
    sources = result.get("sources", [])
    return {
        "created_at": item["created_at"],
        "created_by": item["created_by"],
        "model": item["model"],
        "presentation": item["presentation"],
        "summary": assessed.get("summary", ""),
        "rule_flags": result.get("rule_flags", []),
        "red_flags": assessed.get("red_flags", []),
        "conditions": [{"name": c["name"], "likelihood": c["likelihood"], "sources": c.get("sources", [])}
                       for c in assessed.get("possible_conditions", [])],
        "next_steps": assessed.get("suggested_next_steps", []),
        "sources": [{"number": n, "title": s.get("title", ""), "url": s.get("url", "")}
                    for n, s in enumerate(sources, start=1)],
    }


def build_report(db, patient_id, months=24, today=None):
    """Build a report of ``patient_id``'s record covering the last ``months`` months.

    ``db`` should be the signed-in user's handle: reading the record is permission-checked
    and the user is named as the report's author.
    """
    today = today or date.today()
    start = months_before(today, months).isoformat()
    in_period = lambda value: _day(value) >= start  # noqa: E731

    patient = db.get_patient(patient_id)
    if patient is None:
        raise ValueError("No such patient")
    conditions = db.records("conditions", patient_id)
    observations = [o for o in db.records("observations", patient_id)
                    if o["value"] is not None and in_period(o["recorded_at"])]
    by_name = {}
    for o in observations:
        by_name.setdefault(o["name"], []).append(o)
    notes = db.notes(patient_id)

    return {
        "title": f"Health report: {patient['first_name']} {patient['last_name']}",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generated_by": db.user,
        "generated_by_role": db.role or "system",
        "period": {"from": start, "to": today.isoformat(), "months": months},
        "patient": {
            "id": patient["id"],
            "name": f"{patient['first_name']} {patient['last_name']}",
            "birth_date": patient["birth_date"],
            "age": age_on(patient["birth_date"], today),
            "sex": patient["sex"],
            "synthetic": bool(patient["is_synthetic"]),
            "notes": patient["notes"],
        },
        # Long-term problems matter whenever they started, so active ones aren't limited to the period.
        "active_conditions": [{"name": c["name"], "since": _day(c["onset"])}
                              for c in conditions if not c["resolved"]],
        "resolved_conditions": [{"name": c["name"], "onset": _day(c["onset"]), "resolved": _day(c["resolved"])}
                                for c in conditions if c["resolved"] and in_period(c["resolved"])],
        "visits": [{"date": _day(e["started_at"]), "type": e["kind"], "reason": e["reason"]}
                   for e in db.records("encounters", patient_id) if in_period(e["started_at"])],
        "symptoms": [{"date": _day(s["recorded_at"]), "description": s["description"], "severity": s["severity"]}
                     for s in db.records("symptoms", patient_id) if in_period(s["recorded_at"])],
        "vitals": [_trend(name, rows) for name, rows in sorted(by_name.items(), key=lambda kv: _vital_order(kv[0]))],
        "notes": [{"date": _day(n["created_at"]), "kind": n["kind"], "title": n["title"], "body": n["body"],
                   "author": n["created_by"], "role": n["author_role"], "amended": bool(n["history"]),
                   "follow_up": n["follow_up"]}
                  for n in notes if in_period(n["created_at"])],
        "follow_ups": sorted(({"date": n["follow_up"], "title": n["title"], "author": n["created_by"]}
                              for n in notes if n["follow_up"] and n["follow_up"] >= today.isoformat()),
                             key=lambda f: f["date"]),
        "assessments": [_assessment(a) for a in db.records("assessments", patient_id)
                        if in_period(a["created_at"])],
        "ai_review": None,
    }


def as_text(report, max_chars=12000):
    """A compact plain-text version of the report, for the local model to review."""
    p = report["patient"]
    lines = [f"Patient: {p['age']}-year-old {p['sex'].lower()}. Period: {report['period']['from']} to "
             f"{report['period']['to']}."]
    if p["notes"]:
        lines.append(f"Record notes: {p['notes']}")
    if report["active_conditions"]:
        active = "; ".join(f"{c['name']} (since {c['since']})" for c in report["active_conditions"])
        lines.append(f"Active conditions: {active}")
    if report["resolved_conditions"]:
        lines.append("Resolved in period: " + "; ".join(c["name"] for c in report["resolved_conditions"]))
    # Direction is computed here, not left to the model: it got "decreased from 112 to 114" wrong.
    for v in report["vitals"]:
        if v["count"] == 1:
            lines.append(f"{v['name']}: {v['latest']} {v['unit']} on {v['latest_at']} (one reading).")
            continue
        direction = "unchanged" if v["change"] == 0 else ("rose" if v["change"] > 0 else "fell")
        change = "" if v["change"] == 0 else f" by {abs(v['change']):g}"
        lines.append(f"{v['name']}: {direction}{change}, from {v['first']} on {v['first_at']} to {v['latest']} "
                     f"{v['unit']} on {v['latest_at']}; range {v['min']}–{v['max']}; {v['count']} readings.")
    for s in report["symptoms"][:30]:
        lines.append(f"Symptom {s['date']}: {s['description']}" + (f" ({s['severity']})" if s["severity"] else ""))
    for visit in report["visits"][:30]:
        lines.append(f"Visit {visit['date']} ({visit['type']}): {visit['reason']}")
    for n in report["notes"][:20]:
        lines.append(f"{n['kind']} {n['date']} by {n['role']}: {n['title']}. {n['body']}")
    for a in report["assessments"][:5]:
        lines.append(f"Earlier decision-support assessment {a['created_at'][:10]}: {a['summary']}")
    text = "\n".join(lines)
    return text if len(text) <= max_chars else text[:max_chars] + "\n[record truncated]"
