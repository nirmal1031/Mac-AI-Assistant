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

1. **Install Ollama:** Download and install Ollama from [ollama.com](https://ollama.com).
2. **Pull the Model:** Run the following command in your terminal to download the Qwen 3.5 9B model:
   ```bash
   ollama pull qwen3.5:9b

## Installation & Running from Source

### 1. Clone the Repository
   ```bash
   git clone [https://github.com/nirmal1031/Mac-AI-Assistant.git](https://github.com/nirmal1031/Mac-AI-Assistant.git)
   cd Mac-AI-Assistant

      
