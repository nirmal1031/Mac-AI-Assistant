"""Small UI helpers shared by pages."""

import streamlit as st


def coming_soon(title, icon, phase, description):
    """Placeholder for a page that a later development phase fills in."""
    st.title(f"{icon} {title}")
    st.info(f"Coming in {phase}: {description}")


@st.cache_resource
def _open_library(path):
    from medassist.rag.library import Library
    return Library(path)


def get_library():
    """The shared literature library (one open connection per database file)."""
    from medassist import config
    return _open_library(str(config.LIBRARY_PATH))


@st.cache_resource
def _open_patient_db(path, service):
    from medassist.patients import keystore
    from medassist.patients.db import PatientDB
    return PatientDB(path, keystore.get_or_create_key(service))


def get_patient_db():
    """The shared encrypted patient database; creates it (and its Keychain key) on first use."""
    from medassist import config
    return _open_patient_db(str(config.PATIENTS_PATH), config.KEYCHAIN_SERVICE)


def patient_db_exists():
    """True once a patient database has been created; checking it opens nothing."""
    from medassist import config
    return config.PATIENTS_PATH.exists()


def patient_label(patient):
    from medassist.patients.db import age_on
    synthetic = " · synthetic" if patient["is_synthetic"] else ""
    return (f"{patient['last_name']}, {patient['first_name']} — {patient['sex']}, "
            f"{age_on(patient['birth_date'])} y{synthetic}")
