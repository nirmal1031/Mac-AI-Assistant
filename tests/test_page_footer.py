"""Standing notices sit at the end of the page, not in a warning box at the top.

User feedback: a warning box straight under the title looked unprofessional. The notices stay
on every page they apply to, because the owner's rule is that output is decision support,
never a diagnosis, so they move to a footer rather than disappearing.
"""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from medassist.ui.common import DECISION_SUPPORT, SYNTHETIC_DATA
from tests.fakes import sign_in

APP = str(Path(__file__).resolve().parents[1] / "app.py")
PAGES = "medassist/ui/pages"


def open_page(page, role="doctor"):
    app = AppTest.from_file(APP, default_timeout=30)
    sign_in(app, role)
    app.run()
    app.switch_page(f"{PAGES}/{page}").run()
    assert not app.exception
    return app


def blocks(app):
    """Top-level elements of the main area, in order."""
    return list(app.main)


@pytest.mark.parametrize("page", ["symptom_check.py", "assistant.py", "reports.py"])
def test_decision_support_notice_is_the_last_thing_on_the_page(page):
    app = open_page(page)
    assert not any("Decision support only" in w.value for w in app.warning)  # no box at the top
    last = blocks(app)[-1]
    assert last.type == "caption" and last.value.startswith(DECISION_SUPPORT)
    assert blocks(app)[-2].type == "divider"


def test_footer_appears_even_when_a_page_stops_early():
    """Reports with no patients stops straight away; the notice must still be there."""
    app = open_page("reports.py")
    assert any("No patients yet" in i.value for i in app.info)
    assert blocks(app)[-1].value.startswith(DECISION_SUPPORT)


def test_synthetic_data_notice_moves_to_the_footer(tmp_path):
    from medassist import config
    from medassist.patients import keystore
    from medassist.patients.db import PatientDB
    db = PatientDB(config.PATIENTS_PATH, keystore.get_or_create_key())
    db.add_patient("Jane", "Synthetic", "1980-05-17", "Female", is_synthetic=True)
    db.close()
    for page in ("patients.py", "dashboard.py"):
        app = open_page(page)
        assert not any("synthetic" in i.value.lower() for i in app.info), page
        assert any(c.value == SYNTHETIC_DATA for c in app.caption), page
        assert blocks(app)[-1].value == SYNTHETIC_DATA, page


def test_notes_from_one_page_do_not_leak_onto_the_next():
    app = open_page("symptom_check.py")
    app.switch_page(f"{PAGES}/literature.py").run()
    assert not any(DECISION_SUPPORT in c.value for c in app.caption)
