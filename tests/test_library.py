import pytest

from medassist.rag.library import Library, _fts_query
from tests.fakes import broken_embed, doc, fake_embed

PNEUMONIA = doc("MED:1", "Antibiotics for community acquired pneumonia",
                "Amoxicillin is first line for pneumonia in adults with fever and cough.")
PE = doc("MED:2", "Diagnosing pulmonary embolism", "D-dimer and CT pulmonary angiography for embolism.")
RASH = doc("MED:3", "Tinea corporis treatment", "Topical antifungals clear ringworm rash.")
PATENT = doc("PAT:WO9", "Device for detecting pneumonia bacteria", "Nucleic acid test for pneumonia.",
             kind="patent", venue="")


@pytest.fixture
def library(tmp_path):
    lib = Library(tmp_path / "lib.db", embed=fake_embed, min_similarity=0.2)
    yield lib
    lib.close()


def test_add_stores_new_documents_once(library):
    assert library.add([PNEUMONIA, PE, PATENT], "pneumonia") == 3
    assert library.add([PNEUMONIA, RASH], "skin") == 1
    assert library.count() == 4
    assert (library.count("article"), library.count("patent")) == (3, 1)
    assert library.topics() == [("pneumonia", 3), ("skin", 2)]
    assert library.get("MED:3") == RASH


def test_search_finds_relevant_documents_first(library):
    library.add([PNEUMONIA, PE, RASH, PATENT], "mixed")
    results = library.search("fever and cough, antibiotic for pneumonia?", k=2)
    assert results[0] == PNEUMONIA
    assert RASH not in results


def test_search_can_filter_by_kind(library):
    library.add([PNEUMONIA, PATENT], "pneumonia")
    assert library.search("pneumonia", kind="patent") == [PATENT]


def test_search_falls_back_to_keywords_when_embedding_fails(tmp_path):
    lib = Library(tmp_path / "lib.db", embed=broken_embed)
    assert lib.add([PNEUMONIA, RASH], "t") == 2  # stored even without embeddings
    assert lib.search("ringworm") == [RASH]
    lib.close()


def test_documents_added_without_embeddings_still_found_after_model_returns(tmp_path):
    path = tmp_path / "lib.db"
    Library(path, embed=broken_embed).add([RASH], "t")
    lib = Library(path, embed=fake_embed, min_similarity=0.2)
    assert lib.search("ringworm") == [RASH]
    lib.close()


def test_remove_topic_keeps_documents_other_topics_need(library):
    library.add([PNEUMONIA, PE], "lungs")
    library.add([PNEUMONIA, RASH], "general")
    assert library.remove_topic("lungs") == 1  # PE goes; PNEUMONIA is still in "general"
    assert library.get("MED:2") is None and library.get("MED:1") == PNEUMONIA
    assert library.search("embolism") == []
    assert library.topics() == [("general", 2)]


def test_library_persists_between_opens(tmp_path):
    path = tmp_path / "lib.db"
    Library(path, embed=fake_embed).add([PE], "lungs")
    assert Library(path, embed=fake_embed).count() == 1


@pytest.mark.parametrize("text,expected", [
    ('chest pain "radiating" OR (arm)', '"arm" OR "chest" OR "pain" OR "radiating"'),
    ("a an of", ""),
])
def test_fts_query_is_safe_for_any_text(text, expected):
    assert _fts_query(text) == expected


def test_search_handles_punctuation_only_queries(library):
    library.add([PE], "t")
    assert library.search("?!*") == []


def test_unrelated_documents_are_not_returned(library):
    library.add([PNEUMONIA, PE, RASH], "t")
    assert library.search("fracture of the wrist after a fall") == []
