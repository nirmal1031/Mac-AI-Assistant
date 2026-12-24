"""UI tests for the Literature page, with Europe PMC and the embedding model faked."""

from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from medassist import config
from medassist.rag import europepmc
from medassist.rag.library import Library
from tests.fakes import doc, fake_embed, sign_in

APP = str(Path(__file__).resolve().parents[1] / "app.py")
PAGE = "medassist/ui/pages/literature.py"

ARTICLES = [doc("MED:1", "Antibiotics for community acquired pneumonia", "Amoxicillin for pneumonia."),
            doc("MED:2", "Pulmonary embolism diagnosis", "D-dimer and CT angiography.")]
PATENTS = [doc("PAT:WO1", "Pneumonia detection device", "Nucleic acid test.", kind="patent", venue="")]


@pytest.fixture(autouse=True)
def offline_embeddings():
    with patch("medassist.rag.embeddings.embed", side_effect=fake_embed), \
         patch.object(config, "MIN_SIMILARITY", 0.2):
        yield


def open_page():
    app = AppTest.from_file(APP, default_timeout=30)
    sign_in(app)
    app.run()
    app.switch_page(PAGE).run()
    assert not app.exception
    return app


def seed(*documents, topic="seeded"):
    lib = Library(config.LIBRARY_PATH, embed=fake_embed)
    lib.add(documents, topic)
    lib.close()


def stored_count():
    lib = Library(config.LIBRARY_PATH, embed=fake_embed)
    try:
        return lib.count()
    finally:
        lib.close()


def test_empty_library_explains_what_to_do():
    page = open_page()
    assert any("library is empty" in m.value for m in page.markdown)
    # A caption by the Topic field, not a box at the top of the page (user feedback).
    assert any("Never type patient details here" in c.value for c in page.caption)
    assert not page.info


def test_download_adds_articles_and_patents():
    page = open_page()
    page.text_input(key="lit_topic").set_value("pneumonia")
    by_kind = {"article": ARTICLES, "patent": PATENTS}
    with patch.object(europepmc, "search", side_effect=lambda topic, kind, limit: by_kind[kind]) as search:
        page.button[0].click().run()

    assert not page.exception
    assert {c.args[:2] for c in search.call_args_list} == {("pneumonia", "article"), ("pneumonia", "patent")}
    assert stored_count() == 3
    assert [m.value for m in page.metric] == ["2", "1", "1"]


def test_download_failure_is_reported_without_crashing():
    page = open_page()
    page.text_input(key="lit_topic").set_value("pneumonia")
    with patch.object(europepmc, "search", side_effect=europepmc.LiteratureError("offline")):
        page.button[0].click().run()

    assert not page.exception
    assert stored_count() == 0


def test_offline_search_shows_matching_documents():
    seed(*ARTICLES, *PATENTS)
    page = open_page()
    page.text_input(key="lit_search").set_value("amoxicillin for pneumonia").run()

    titles = [e.label for e in page.expander if e.label != "Topics"]
    assert titles[0] == "Antibiotics for community acquired pneumonia"
    assert "Pulmonary embolism diagnosis" not in titles


def test_removing_a_topic_deletes_its_documents():
    seed(*ARTICLES, topic="lungs")
    page = open_page()
    page.selectbox[0].set_value("lungs").run()
    page.button(key="lit_remove").click().run()

    assert not page.exception
    assert stored_count() == 0
