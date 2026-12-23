# Mac AI Assistant

A privacy-focused, native macOS desktop AI application powered by local LLM inference (**Ollama**) and **Streamlit** wrapped in a native **pywebview** desktop window. Designed specifically for Apple Silicon (M1/M2/M3/M4) Macs.

---

## Key Features

* **100% Private & Local Inference:** Powered by Ollama running open-weights models (`qwen3.5:9b`) locally on your machine.
* **Native Desktop Experience:** Runs as a standalone macOS application via `pywebview` rather than forcing open browser tabs.
* **AI Image Generation:** Built-in keyword detection to generate images on demand using the Pollinations.ai API engine.
* **Configurable Model Parameters:** Adjust temperature, top-p, and context windows dynamically inside the sidebar UI.
* **Offline First:** All text processing, chat history, and prompt handling remain entirely on your local device.

---

## Tech Stack

| Component | Technology |
| :--- | :--- |
| **GUI Framework** | Streamlit + `pywebview` |
| **Local LLM Engine** | Ollama (`qwen3.5:9b`) |
| **Image Generation** | Pollinations.ai API |
| **Bundling & Packaging** | PyInstaller & `create-dmg` |
| **Language** | Python 3.11+ |

---

## Prerequisites

* A Mac with Apple Silicon (M1/M2/M3/M4)
* Python 3.11 or newer
* **Ollama:** download and install it from [ollama.com](https://ollama.com), then pull the model:
  ```bash
  ollama pull qwen3.5:9b
  ```

---

## Installation & Running from Source

### 1. Clone the repository
```bash
git clone https://github.com/nirmal1031/Mac-AI-Assistant.git
cd Mac-AI-Assistant
```

### 2. Create a virtual environment and install dependencies
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 3. Run the app
As a native desktop window. This starts Ollama for you if it isn't already running, and stops it again when you close the window:
```bash
python desktop.py
```

Or in a browser, which is handy while developing. Start Ollama yourself first with `ollama serve`, then:
```bash
streamlit run app.py
```

---

## Running the Tests
The tests mock Ollama and the image API, so they need no running server or network access:
```bash
pip install pytest
pytest
```

---

## Building the macOS App
```bash
pip install pyinstaller
python build_app.py
```
The app bundle is written to `dist/AIAssistant.app`. Ollama must still be installed on any Mac that runs it, with the model pulled.
