"""The local literature library: a single SQLite file, searchable fully offline.

Search combines keyword matching (SQLite FTS5) with search by meaning (embeddings compared
in memory with numpy), merged by reciprocal rank fusion. At a few thousand abstracts a
brute-force comparison takes milliseconds, so no vector-database extension is needed.
If the embedding model is unavailable, search falls back to keywords alone.
"""

import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from medassist import config
from medassist.rag import embeddings
from medassist.rag.europepmc import Document

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    doc_id    TEXT PRIMARY KEY,
    kind      TEXT NOT NULL,
    title     TEXT NOT NULL,
    abstract  TEXT NOT NULL,
    authors   TEXT NOT NULL,
    venue     TEXT NOT NULL,
    year      INTEGER,
    url       TEXT NOT NULL,
    added_at  TEXT NOT NULL,
    embedding BLOB
);
-- A document can arrive with several topics; it is deleted when its last topic is removed.
CREATE TABLE IF NOT EXISTS document_topics (
    doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    topic  TEXT NOT NULL,
    PRIMARY KEY (doc_id, topic)
);
CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(doc_id UNINDEXED, title, abstract);
"""

# Reciprocal rank fusion constant; 60 is the value from the original RRF paper.
RRF_K = 60
CANDIDATES_PER_METHOD = 50


def _fts_query(text):
    """Turn free text into a safe FTS5 query: any of its words, each quoted."""
    words = {w for w in re.findall(r"\w+", text.lower()) if len(w) > 2}
    return " OR ".join(f'"{w}"' for w in sorted(words))


class Library:
    def __init__(self, path, embed=None, min_similarity=None):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        # One connection shared by Streamlit's threads; the lock serialises access.
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.executescript(SCHEMA)
        self._lock = threading.Lock()
        # Looked up at call time so tests can substitute the embedding model.
        self._embed = embed or (lambda texts, kind="document": embeddings.embed(texts, kind=kind))
        # Search by meaning always has a "nearest" document; below this cosine similarity it
        # is not relevant and must not be offered to the model as evidence.
        self._min_similarity = config.MIN_SIMILARITY if min_similarity is None else min_similarity

    def close(self):
        self._db.close()

    # --- Adding and removing -------------------------------------------------
    def add(self, documents, topic):
        """Store documents under ``topic``; returns how many were new to the library.

        Embeddings are computed only for new documents. If the embedding model is not
        available the documents are still stored and remain keyword-searchable.
        """
        topic = topic.strip()
        with self._lock:
            existing = {r[0] for r in self._db.execute("SELECT doc_id FROM documents")}
        new = [d for d in {d.doc_id: d for d in documents}.values() if d.doc_id not in existing]

        vectors = [None] * len(new)
        if new:
            try:
                matrix = self._embed([f"{d.title}. {d.abstract}" for d in new], kind="document")
                vectors = [row.astype(np.float32).tobytes() for row in matrix]
            except Exception:
                pass  # keyword search still works; embeddings can be added later

        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        inserted = 0
        with self._lock, self._db:
            for doc, vector in zip(new, vectors):
                # Another session may have stored the same document since the check above.
                cursor = self._db.execute(
                    "INSERT OR IGNORE INTO documents VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (doc.doc_id, doc.kind, doc.title, doc.abstract, doc.authors, doc.venue,
                     doc.year, doc.url, now, vector),
                )
                if cursor.rowcount:
                    inserted += 1
                    self._db.execute(
                        "INSERT INTO documents_fts (doc_id, title, abstract) VALUES (?, ?, ?)",
                        (doc.doc_id, doc.title, doc.abstract),
                    )
            # Only link documents that still exist: a topic may have been removed meanwhile.
            self._db.executemany(
                "INSERT OR IGNORE INTO document_topics SELECT ?, ? "
                "WHERE EXISTS (SELECT 1 FROM documents WHERE doc_id = ?)",
                [(d.doc_id, topic, d.doc_id) for d in documents],
            )
        return inserted

    def remove_topic(self, topic):
        """Remove a topic, and every document that no other topic still needs."""
        with self._lock, self._db:
            self._db.execute("DELETE FROM document_topics WHERE topic = ?", (topic,))
            orphans = [r[0] for r in self._db.execute(
                "SELECT doc_id FROM documents WHERE doc_id NOT IN (SELECT doc_id FROM document_topics)")]
            self._db.executemany("DELETE FROM documents_fts WHERE doc_id = ?", [(o,) for o in orphans])
            self._db.executemany("DELETE FROM documents WHERE doc_id = ?", [(o,) for o in orphans])
        return len(orphans)

    # --- Reading -------------------------------------------------------------
    def count(self, kind=None):
        sql, args = "SELECT COUNT(*) FROM documents", ()
        if kind:
            sql, args = sql + " WHERE kind = ?", (kind,)
        with self._lock:
            return self._db.execute(sql, args).fetchone()[0]

    def topics(self):
        """[(topic, number of documents)] sorted by topic."""
        with self._lock:
            return [tuple(r) for r in self._db.execute(
                "SELECT topic, COUNT(*) FROM document_topics GROUP BY topic ORDER BY topic")]

    def get(self, doc_id):
        with self._lock:
            row = self._db.execute("SELECT * FROM documents WHERE doc_id = ?", (doc_id,)).fetchone()
        return self._to_document(row) if row else None

    @staticmethod
    def _to_document(row):
        return Document(row["doc_id"], row["kind"], row["title"], row["abstract"], row["authors"],
                        row["venue"], row["year"], row["url"])

    # --- Searching -----------------------------------------------------------
    def _keyword_ranking(self, query, kind):
        fts = _fts_query(query)
        if not fts:
            return []
        sql = ("SELECT f.doc_id FROM documents_fts f JOIN documents d ON d.doc_id = f.doc_id "
               "WHERE documents_fts MATCH ?")
        args = [fts]
        if kind:
            sql += " AND d.kind = ?"
            args.append(kind)
        sql += " ORDER BY bm25(documents_fts) LIMIT ?"
        args.append(CANDIDATES_PER_METHOD)
        with self._lock:
            return [r[0] for r in self._db.execute(sql, args)]

    def _semantic_ranking(self, query, kind):
        """(relevant doc ids by meaning, best first; query vector size), or (None, None).

        None means search by meaning isn't possible — no usable embeddings, or the embedding
        model is unavailable — and the caller relies on keywords alone. Only embeddings the
        same size as the query's are compared: ones made by a previously configured model
        are skipped (those documents stay keyword-searchable) rather than crashing search.
        """
        try:
            query_vector = np.asarray(self._embed([query], kind="query")[0], dtype=np.float32)
        except Exception:
            return None, None
        width = query_vector.size * 4  # bytes per stored float32 embedding of this model
        sql, args = "SELECT doc_id, embedding FROM documents WHERE length(embedding) = ?", [width]
        if kind:
            sql += " AND kind = ?"
            args.append(kind)
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        if not rows:
            return None, None
        matrix = np.frombuffer(b"".join(r["embedding"] for r in rows), dtype=np.float32)
        scores = matrix.reshape(len(rows), -1) @ query_vector
        best = np.argsort(-scores)[:CANDIDATES_PER_METHOD]
        return [rows[i]["doc_id"] for i in best if scores[i] >= self._min_similarity], width

    def _without_usable_embeddings(self, width):
        with self._lock:
            return {r[0] for r in self._db.execute(
                "SELECT doc_id FROM documents WHERE embedding IS NULL OR length(embedding) != ?", (width,))}

    def search(self, query, k=10, kind=None):
        """Return up to ``k`` Documents relevant to ``query``, best first.

        When search by meaning works, it decides *which* documents are relevant (similarity
        at least ``min_similarity``) and keyword matches only help order them, because
        keywords alone match common words like "pain" in unrelated papers. Documents without
        a usable embedding can still be found by keyword.
        """
        keyword = self._keyword_ranking(query, kind)
        semantic, width = self._semantic_ranking(query, kind)
        if semantic is not None:
            allowed = set(semantic) | self._without_usable_embeddings(width)
            keyword = [doc_id for doc_id in keyword if doc_id in allowed]

        fused = {}
        for ranking in (keyword, semantic or []):
            for rank, doc_id in enumerate(ranking):
                fused[doc_id] = fused.get(doc_id, 0.0) + 1.0 / (RRF_K + rank + 1)
        best = sorted(fused, key=fused.get, reverse=True)
        # A document can be removed by another session between ranking and fetching.
        found = (self.get(doc_id) for doc_id in best)
        return [d for d in found if d is not None][:k]
