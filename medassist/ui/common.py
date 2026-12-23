"""Small UI helpers shared by pages."""

import streamlit as st


def coming_soon(title, icon, phase, description):
    """Placeholder for a page that a later development phase fills in."""
    st.title(f"{icon} {title}")
    st.info(f"Coming in {phase}: {description}")
