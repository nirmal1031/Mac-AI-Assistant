import streamlit as st

from medassist.rag import europepmc
from medassist.ui.common import get_library

KINDS = {"Journal articles": "article", "Patents": "patent"}

st.title("📚 Literature")
st.caption(
    "Build an offline library of journal articles and patents. Symptom Check searches it on "
    "this Mac and cites what it finds."
)
library = get_library()

# --- Download --------------------------------------------------------------
st.subheader("Add a topic")
with st.form("download"):
    topic = st.text_input("Topic", placeholder="e.g. community-acquired pneumonia", key="lit_topic")
    # Next to the field it's about, rather than in a box at the top of the page.
    st.caption("🔒 Only this topic is sent online, to Europe PMC (EMBL-EBI: PubMed, PubMed Central and "
               "European patents). **Never type patient details here.** Searching the library afterwards "
               "works offline.")
    kinds = st.multiselect("Include", list(KINDS), default=list(KINDS))
    per_kind = st.number_input("Maximum per type", min_value=10, max_value=1000, value=100, step=10)
    submitted = st.form_submit_button("Download", type="primary")

if submitted:
    if not topic.strip() or not kinds:
        st.warning("Enter a topic and choose at least one type.")
    else:
        with st.status(f"Adding “{topic.strip()}” to the library...", expanded=True) as status:
            added = 0
            try:
                for label in kinds:
                    st.write(f"Downloading {label.lower()}...")
                    documents = europepmc.search(topic, KINDS[label], limit=int(per_kind))
                    st.write(f"Indexing {len(documents)} {label.lower()} on this Mac...")
                    added += library.add(documents, topic)
            except (europepmc.LiteratureError, ValueError) as e:
                status.update(label=f"Download failed: {e}", state="error")
            else:
                status.update(label=f"Added {added} new documents for “{topic.strip()}”.", state="complete")

# --- Library contents ------------------------------------------------------
st.subheader("Your library")
total = library.count()
if not total:
    st.write("The library is empty. Add a topic above.")
else:
    col_articles, col_patents, col_topics = st.columns(3)
    col_articles.metric("Articles", library.count("article"))
    col_patents.metric("Patents", library.count("patent"))
    topics = library.topics()
    col_topics.metric("Topics", len(topics))

    with st.expander("Topics"):
        st.dataframe(
            [{"Topic": t, "Documents": n} for t, n in topics], hide_index=True, width="stretch",
        )
        to_remove = st.selectbox("Remove a topic", [""] + [t for t, _ in topics])
        if st.button("Remove", disabled=not to_remove, key="lit_remove"):
            removed = library.remove_topic(to_remove)
            # A toast survives the rerun that refreshes the counts above.
            st.toast(f"Removed “{to_remove}” ({removed} documents no longer needed by other topics).")
            st.rerun()

    # --- Search ------------------------------------------------------------
    st.subheader("Search the library (offline)")
    col_query, col_kind = st.columns([3, 1])
    query = col_query.text_input("Search", placeholder="e.g. antibiotic choice in elderly patients", key="lit_search")
    kind_label = col_kind.selectbox("Type", ["All", *KINDS])
    if query.strip():
        results = library.search(query, k=20, kind=KINDS.get(kind_label))
        if not results:
            st.write("No matches.")
        for doc in results:
            where = "Patent" if doc.kind == "patent" else (doc.venue or "Article")
            year = f" · {doc.year}" if doc.year else ""
            with st.expander(f"{doc.title}"):
                st.caption(f"{where}{year} · {doc.authors[:200]}")
                st.write(doc.abstract)
                st.markdown(f"[Open source ↗]({doc.url})")
