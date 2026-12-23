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
