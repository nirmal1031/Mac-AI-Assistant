import streamlit as st

from medassist import config
from medassist.core import llm, models
from medassist.ui.common import DECISION_SUPPORT, footer_note

st.title(f"🩺 {config.APP_NAME}")
st.caption(f"Runs entirely on this Mac · {models.chat_model()} via Ollama")
footer_note(DECISION_SUPPORT)

st.sidebar.header("⚙️ Model Settings")
temperature = st.sidebar.slider(
    "Temperature",
    min_value=0.0,
    max_value=1.0,
    value=config.DEFAULT_TEMPERATURE,
    step=0.05,
    help="Lower values make output more direct and factual; higher values increase creativity.",
)
num_ctx = st.sidebar.select_slider(
    "Context Window (Tokens)",
    options=config.CONTEXT_WINDOW_OPTIONS,
    value=config.DEFAULT_CONTEXT_WINDOW,
    help="How much of the conversation the model can remember.",
)
if st.sidebar.button("Clear Chat Memory"):
    st.session_state["messages"] = []
    st.rerun()

if "messages" not in st.session_state:
    st.session_state["messages"] = []

for msg in st.session_state["messages"]:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

if user_input := st.chat_input("Ask a question..."):
    st.session_state["messages"].append({"role": "user", "content": user_input})
    with st.chat_message("user"):
        st.markdown(user_input)

    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            try:
                reply = llm.chat(st.session_state["messages"], temperature=temperature, num_ctx=num_ctx)
            except llm.ModelError as e:
                st.error(str(e))
            except Exception as e:
                st.error(f"Error communicating with Ollama: {e}")
            else:
                st.markdown(reply)
                st.session_state["messages"].append({"role": "assistant", "content": reply})
