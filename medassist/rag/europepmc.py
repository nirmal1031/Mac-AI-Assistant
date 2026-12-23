"""Download article and patent abstracts from Europe PMC.

Europe PMC (run by EMBL-EBI) covers PubMed/MEDLINE, PubMed Central and European Patent
Office patents, and needs no API key. Only the *topic* typed on the Literature page is
sent; patient descriptions are never searched online — they only query the local library.
"""

import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

API_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
USER_AGENT = "MedAssist/0.1 (offline medical literature library)"
MAX_PAGE_SIZE = 1000

# Restricts a search to one kind of document.
KIND_FILTERS = {
    "article": "(SRC:MED OR SRC:PMC)",
    "patent": "SRC:PAT",
}


class LiteratureError(Exception):
    """Europe PMC could not be reached or rejected the query."""


@dataclass(frozen=True)
class Document:
    doc_id: str     # "<source>:<id>", e.g. "MED:28613500" or "PAT:WO2011150944"
    kind: str       # "article" or "patent"
    title: str
    abstract: str
    authors: str    # authors, or applicants/inventors for patents
    venue: str      # journal title; empty for patents
    year: int | None
    url: str


def _clean(text):
    """Europe PMC abstracts contain HTML tags and entities; reduce them to plain text."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    return re.sub(r"\s+", " ", text).strip()


def _url(source, record_id):
    if source == "MED":
        return f"https://pubmed.ncbi.nlm.nih.gov/{record_id}/"
    return f"https://europepmc.org/article/{source}/{record_id}"


def parse_result(result, kind):
    """Turn one Europe PMC result into a Document, or None if it has no title or abstract."""
    title, abstract = _clean(result.get("title")), _clean(result.get("abstractText"))
    source, record_id = result.get("source"), result.get("id")
    if not (title and abstract and source and record_id):
        return None
    year = result.get("pubYear")
    return Document(
        doc_id=f"{source}:{record_id}",
        kind=kind,
        title=title,
        abstract=abstract,
        authors=_clean(result.get("authorString")),
        venue=_clean((result.get("journalInfo") or {}).get("journal", {}).get("title")),
        year=int(year) if str(year).isdigit() else None,
        url=_url(source, record_id),
    )


def _fetch_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise LiteratureError(f"Could not reach Europe PMC: {e}") from e


def build_query(topic, kind):
    topic = topic.strip()
    if not topic:
        raise ValueError("Enter a topic to download")
    return f"({topic}) AND HAS_ABSTRACT:Y AND {KIND_FILTERS[kind]}"


def search(topic, kind, limit=100, fetch=_fetch_json):
    """Return up to ``limit`` documents of ``kind`` ("article" or "patent") about ``topic``."""
    query = build_query(topic, kind)
    documents, cursor, seen = [], "*", set()
    while len(documents) < limit:
        params = {
            "query": query, "format": "json", "resultType": "core",
            "pageSize": min(MAX_PAGE_SIZE, limit - len(documents)), "cursorMark": cursor,
        }
        page = fetch(f"{API_URL}?{urllib.parse.urlencode(params)}")
        results = (page.get("resultList") or {}).get("result") or []
        for result in results:
            doc = parse_result(result, kind)
            if doc and doc.doc_id not in seen:
                seen.add(doc.doc_id)
                documents.append(doc)
        next_cursor = page.get("nextCursorMark")
        if not results or not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor
    return documents[:limit]
