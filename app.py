import streamlit as st
import ollama
import requests
from io import BytesIO
from PIL import Image


# Page setup
st.set_page_config(page_title="AI-Assistant", page_icon="🤖", layout="wide")
st.title("🤖 Local Personal AI Assistant")
st.caption("Powered by qwen3.5:9b on Apple Silicon M4")

# Sidebar: Model Parameters & Controls
st.sidebar.header("⚙️ Model Settings")

# Temperature: Controls randomness (0.0 = concise/deterministic, 1.0 = creative)
temperature = st.sidebar.slider(
    "Temperature", 
    min_value=0.0, 
    max_value=1.0, 
    value=0.7, 
    step=0.05,
    help="Lower values make output more direct and factual; higher values increase creativity."
)

# Context Window: Controls token memory size (Ollama default is 2048 tokens)
num_ctx = st.sidebar.select_slider(
    "Context Window (Tokens)",
    options=[2048, 4096, 8192, 16384, 32768],
    value=8192,
    help="Expand token memory for long conversations. 8192 is ideal for M4 Mac unified memory."
)

if st.sidebar.button("Clear Chat Memory"):
    st.session_state["messages"] = []
    st.rerun()


# Initialize chat history in session state
if "messages" not in st.session_state:
    st.session_state["messages"] = []

# Display previous conversation
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        if msg.get("type") == "image":
            st.image(msg["content"], caption="Generated Image")
        else:
            st.markdown(msg["content"])


# Helper function: Generate Image (using lightweight fast rendering)
def generate_image(prompt: str):
    #Encodes promt into an image URL via Pollination engine
    formatted_prompt = prompt.replace(" ", "%20")
    url = f"https://image.pollinations.ai/prompt/{formatted_prompt}?width=800&height=800&nologo=true"
    response = requests.get(url)
    if response.status_code == 200:
        return Image.open(BytesIO(response.content))
    return None

# User Input Handling
if user_input := st.chat_input("Ask a question or request an image (e.g., 'Draw a cyberpuck city')..."):
    #Render user prompt
    st.session_state.messages.append({"role": "user", "content": user_input, "type": "text"})
    with st.chat_message("user"):
        st.markdown(user_input)


    # Intent Detection: Image vs Text Chat
    image_keywords = ["generate image", "draw", "create an image", "picture of", "render", "generate an image", "generate the image"]
    is_image_request = any(kw in user_input.lower() for kw in image_keywords)

    with st.chat_message("assistant"):
        if is_image_request:
            with st.spinner("🎨 Generating image"):
                img = generate_image(user_input)
                if img:
                    st.image(img, caption=user_input)
                    st.session_state.messages.append({"role": "assistant", "content": img, "type": "image"})
                else:
                    error_msg = "Failed to generate image. Please try again."
                    st.error(error_msg)
                    st.session_state.messages.append({"role": "assistant", "content": error_msg, "type": "text"})

        else:
            # Handle text LLM chat via local ollama
            with st.spinner("Thinking..."):
                try:
                    # Prepare history for context
                    formatted_messages = [
                        {"role": m["role"], "content": str(m["content"])}
                        for m in st.session_state.messages if m.get("type") != "image"
                    ]

                    response = ollama.chat(
                        model="qwen3.5:9b",
                        messages=formatted_messages,
                        options={"temperature": temperature, "num_ctx": num_ctx},
                    )
                    reply = response["message"]["content"]

                    st.markdown(reply)
                    st.session_state.messages.append({"role": "assistant", "content": reply, "type": "text"})
                except Exception as e:
                    st.error(f"Error communicating with Ollama: {e}")    
