"""Cohort tables for the dashboard: plain pandas, no Streamlit, so they can be tested directly."""

from datetime import date

import pandas as pd

from medassist.patients.db import age_on
from medassist.reports.builder import friendly_unit, months_before

LATEST_COLUMNS = {"Systolic blood pressure": "Systolic", "Diastolic blood pressure": "Diastolic",
                  "Heart rate": "Heart rate", "Body mass index": "BMI"}


def load(db, today=None):
    """Every table the dashboard needs, as DataFrames, from the signed-in user's handle."""
    today = today or date.today()
    patients = pd.DataFrame(db.cohort("patients"))
    if patients.empty:
        return None
    patients["age"] = [age_on(b, today) for b in patients["birth_date"]]
    patients["name"] = patients["first_name"] + " " + patients["last_name"]
    frames = {"patients": patients}
    for table in ("conditions", "encounters", "observations", "symptoms", "clinical_notes"):
        frames[table] = pd.DataFrame(db.cohort(table))
    if not frames["observations"].empty:
        obs = frames["observations"]
        obs["date"] = pd.to_datetime(obs["recorded_at"].str[:10])
        obs["unit"] = obs["unit"].map(friendly_unit)
    if not frames["encounters"].empty:
        frames["encounters"]["date"] = pd.to_datetime(frames["encounters"]["started_at"].str[:10])
    return frames


def active_conditions(frames):
    c = frames["conditions"]
    return c[c["resolved"].isna()] if not c.empty else c


def filter_patients(frames, sexes=(), age_range=(0, 200), conditions=()):
    """Patient ids matching every filter given."""
    p = frames["patients"]
    keep = p["age"].between(*age_range)
    if sexes:
        keep &= p["sex"].isin(sexes)
    ids = set(p.loc[keep, "id"])
    if conditions:
        active = active_conditions(frames)
        for name in conditions:
            ids &= set(active.loc[active["name"] == name, "patient_id"])
    return ids


def restrict(frames, ids):
    """The frames with only the given patients' rows."""
    out = {"patients": frames["patients"][frames["patients"]["id"].isin(ids)]}
    for name, frame in frames.items():
        if name != "patients":
            out[name] = frame[frame["patient_id"].isin(ids)] if not frame.empty else frame
    return out


def patient_table(frames, today=None):
    """One row per patient: demographics, active conditions, last visit, latest key vitals, next follow-up."""
    today = (today or date.today()).isoformat()
    p = frames["patients"]
    names = {"id": "Patient", "name": "Name", "age": "Age", "sex": "Sex"}
    table = p[list(names)].rename(columns=names).set_index("Patient")
    active = active_conditions(frames)
    table["Active conditions"] = active.groupby("patient_id").size() if not active.empty else 0
    if not frames["encounters"].empty:
        table["Last visit"] = frames["encounters"].groupby("patient_id")["date"].max().dt.date
    obs = frames["observations"]
    for name, column in LATEST_COLUMNS.items():
        rows = obs[obs["name"] == name] if not obs.empty else obs
        if not rows.empty:
            table[column] = rows.sort_values("recorded_at").groupby("patient_id")["value"].last()
    notes = frames["clinical_notes"]
    if not notes.empty:
        due = notes[notes["follow_up"].notna() & (notes["follow_up"] >= today)]
        if not due.empty:
            table["Next follow-up"] = due.groupby("patient_id")["follow_up"].min()
    table["Active conditions"] = table["Active conditions"].fillna(0).astype(int)
    return table.reset_index()


def visits_per_month(frames, months=24, today=None):
    e = frames["encounters"]
    if e.empty:
        return e
    since = pd.Timestamp(months_before(today or date.today(), months))
    recent = e[e["date"] >= since].copy()
    recent["month"] = recent["date"].dt.to_period("M").dt.to_timestamp()
    return recent.groupby(["month", "kind"]).size().reset_index(name="visits")


def top_counts(series, n=10):
    counts = series.dropna().astype(str).str.strip()
    counts = counts[counts != ""].value_counts().head(n)
    return counts.rename_axis("item").reset_index(name="count")


def measurement(frames, name):
    """(latest value per patient, monthly cohort median) for one measurement."""
    obs = frames["observations"]
    rows = obs[obs["name"] == name] if not obs.empty else obs
    if rows.empty:
        return rows, rows
    latest = rows.sort_values("recorded_at").groupby("patient_id")["value"].last().reset_index()
    monthly = rows.assign(month=rows["date"].dt.to_period("M").dt.to_timestamp()) \
        .groupby("month")["value"].median().reset_index(name="median")
    return latest, monthly
