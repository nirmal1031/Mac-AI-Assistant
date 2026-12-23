import json
import urllib.parse

import pytest

from medassist.rag import europepmc


def result(n, source="MED", abstract="Abstract text.", **extra):
    return {"id": str(n), "source": source, "title": f"Title {n}", "abstractText": abstract,
            "authorString": "Smith J, Lee K.", "pubYear": "2023",
            "journalInfo": {"journal": {"title": "Chest"}}, **extra}


def test_parse_result_cleans_html_and_builds_links():
    doc = europepmc.parse_result(result(1, abstract="<h4>Background</h4>Fever &amp; cough<i>.</i>"), "article")
    assert doc.doc_id == "MED:1"
    assert doc.abstract == "Background Fever & cough ."
    assert doc.venue == "Chest" and doc.year == 2023
    assert doc.url == "https://pubmed.ncbi.nlm.nih.gov/1/"

    patent = europepmc.parse_result(result("WO1", source="PAT", journalInfo=None), "patent")
    assert patent.url == "https://europepmc.org/article/PAT/WO1"
    assert patent.venue == ""


@pytest.mark.parametrize("missing", ["title", "abstractText", "id", "source"])
def test_results_without_essentials_are_skipped(missing):
    r = result(1)
    del r[missing]
    assert europepmc.parse_result(r, "article") is None


def test_query_restricts_kind_and_requires_abstracts():
    assert europepmc.build_query(" asthma ", "patent") == "(asthma) AND HAS_ABSTRACT:Y AND SRC:PAT"
    with pytest.raises(ValueError):
        europepmc.build_query("   ", "article")


def test_search_follows_cursor_pages_and_stops_at_limit():
    pages = {
        "*": {"resultList": {"result": [result(1), result(2)]}, "nextCursorMark": "c2"},
        "c2": {"resultList": {"result": [result(2), result(3), result(4)]}, "nextCursorMark": "c3"},
    }
    requested = []

    def fake_fetch(url):
        params = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        requested.append(params)
        return pages[params["cursorMark"]]

    docs = europepmc.search("pneumonia", "article", limit=3, fetch=fake_fetch)

    assert [d.doc_id for d in docs] == ["MED:1", "MED:2", "MED:3"]  # duplicate MED:2 dropped
    assert requested[0]["query"] == "(pneumonia) AND HAS_ABSTRACT:Y AND (SRC:MED OR SRC:PMC)"
    assert requested[0]["pageSize"] == "3" and requested[1]["pageSize"] == "1"


def test_search_stops_when_results_run_out():
    calls = []

    def fake_fetch(url):
        calls.append(url)
        return {"resultList": {"result": [result(1)]}, "nextCursorMark": "*"}

    assert len(europepmc.search("rare", "article", limit=50, fetch=fake_fetch)) == 1
    assert len(calls) == 1


def test_network_errors_become_literature_errors(monkeypatch):
    def fail(*args, **kwargs):
        raise europepmc.urllib.error.URLError("offline")

    monkeypatch.setattr(europepmc.urllib.request, "urlopen", fail)
    with pytest.raises(europepmc.LiteratureError):
        europepmc.search("asthma", "article", limit=1)


def test_live_response_shape_is_parsed():
    """A trimmed real Europe PMC response, to catch format drift without network access."""
    page = json.loads('{"hitCount": 1, "nextCursorMark": "x", "resultList": {"result": [{"id": "28613500",'
                      ' "source": "MED", "pmid": "28613500", "title": "Community-Acquired Pneumonia",'
                      ' "authorString": "Doe J.", "pubYear": "2026", "abstractText": "CAP is common."}]}}')
    (doc,) = europepmc.search("cap", "article", limit=1, fetch=lambda url: page)
    assert (doc.doc_id, doc.year, doc.venue) == ("MED:28613500", 2026, "")
