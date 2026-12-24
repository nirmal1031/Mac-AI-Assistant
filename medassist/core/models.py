"""Which local Ollama model MedAssist uses, so a more powerful Mac can run a larger one.

The choice is one setting for the whole Mac (every user), kept in ``settings.json`` in the data
folder and changed by an administrator on the Settings page. It is read on every model call,
so a change applies straight away. Only models installed on this Mac are accepted: Ollama
":cloud" models run on ollama.com, which would send patient text off the Mac, so they are
refused here and again whenever the setting is read. The embedding model for the literature
library stays fixed, because stored embeddings only match the model that made them.
"""

import functools
import json
import os

import httpx
import ollama

from medassist import OLLAMA_URL, config

SETTINGS_FILE = "settings.json"
# Roughly what each tier of Mac memory runs well (model file plus room for the context and
# the rest of the Mac). Guidance only: the Settings page shows it next to the Mac's memory.
MEMORY_GUIDE = [
    (16, "up to about 9-14B parameters (the default model is 9B)"),
    (32, "up to about 27-32B parameters"),
    (64, "up to about 70B parameters at 4-bit"),
    (128, "70B-class models at higher precision, or larger mixture-of-experts models"),
]


class ModelChoiceError(Exception):
    """The model can't be used; the message is fit to show the user."""


def is_cloud_name(name):
    base = (name or "").strip().lower()
    return base.endswith((":cloud", "-cloud")) or ":cloud-" in base or "-cloud:" in base


def _settings_path():
    return config.DATA_DIR / SETTINGS_FILE


def _read_settings():
    try:
        settings = json.loads(_settings_path().read_text())
    except (OSError, ValueError):
        return {}
    return settings if isinstance(settings, dict) else {}  # e.g. a hand-edited list


def chat_model():
    """The model every assessment, plan, review and chat uses right now."""
    chosen = _read_settings().get("model")
    if not isinstance(chosen, str) or not chosen.strip() or is_cloud_name(chosen):
        return config.MODEL  # a hand-edited cloud model is never used
    return chosen.strip()


def is_default():
    return chat_model() == config.MODEL


def set_chat_model(name):
    """Use ``name`` from now on (None goes back to the default). Checks it first."""
    settings = _read_settings()
    if name is None or name == config.MODEL:
        settings.pop("model", None)
    else:
        problems = check(name)
        if problems:
            raise ModelChoiceError(" ".join(problems))
        settings["model"] = name
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    temporary = _settings_path().with_suffix(".tmp")
    temporary.write_text(json.dumps(settings, indent=2))
    os.replace(temporary, _settings_path())  # never a half-written file


# --- What Ollama says about a model ------------------------------------------------------
# Ollama's /api/show returns "capabilities" (e.g. ["completion", "vision", "thinking"], Ollama
# 0.6.4+) and, for cloud models, "remote_host"/"remote_model". The raw JSON is read here, rather
# than ollama.show(), because the library's ShowResponse (0.6.x) drops the remote fields.
@functools.lru_cache(maxsize=32)
def _show(name):
    response = httpx.post(f"{OLLAMA_URL}/api/show", json={"model": name}, timeout=10)
    response.raise_for_status()
    return response.json()


def info(name):
    """{"capabilities", "remote", "parameters", "quantization", "family"} for a local model.

    Raises ModelChoiceError if Ollama can't be reached or doesn't have the model."""
    try:
        shown = _show(name)
    except httpx.HTTPStatusError as e:
        raise ModelChoiceError(f"{name} isn't installed in Ollama on this Mac.") from e
    except httpx.HTTPError as e:
        raise ModelChoiceError(f"Ollama isn't responding, so {name} can't be checked ({e}).") from e
    details = shown.get("details") or {}
    return {
        "capabilities": list(shown.get("capabilities") or []),
        "remote": bool(shown.get("remote_host") or shown.get("remote_model")),
        "parameters": details.get("parameter_size") or "",
        "quantization": details.get("quantization_level") or "",
        "family": details.get("family") or "",
    }


def supports(name, capability):
    """True if ``name`` has ``capability`` ("vision", "thinking"...). False when it can't be
    checked: leaving an option out is the cautious choice, and if Ollama is down the model call
    itself then reports that clearly."""
    if name == config.MODEL:
        return True  # the default, qwen3.5:9b, has text, vision and thinking (checked live)
    try:
        return capability in info(name)["capabilities"]
    except ModelChoiceError:
        return False


def check(name):
    """Reasons ``name`` can't be MedAssist's model ([] if it can)."""
    name = (name or "").strip()
    if not name:
        return ["Choose a model."]
    if is_cloud_name(name):
        return [f"{name} is an Ollama cloud model: it runs on ollama.com, so patient text would leave "
                "this Mac. Only local models can be used."]
    try:
        details = info(name)
    except ModelChoiceError as e:
        return [str(e)]
    if details["remote"]:
        return [f"{name} runs on a remote server, not this Mac. Only local models can be used."]
    if "completion" not in details["capabilities"]:
        return [f"{name} can't write answers (it's an embedding or other special-purpose model)."]
    return []


def notes(name):
    """What changes with ``name`` compared with the default model, for the Settings page."""
    try:
        capabilities = info(name)["capabilities"]
    except ModelChoiceError:
        return []
    out = []
    if "vision" not in capabilities:
        out.append("It can't read images: Symptom Check will skip clinical photos.")
    if "thinking" not in capabilities:
        out.append("It has no thinking mode: \"Deeper reasoning\" answers the same way as normal.")
    return out


def installed():
    """Local models that can write answers, largest first:
    [{"name", "size_gb", "parameters", "quantization"}]. Cloud models are left out."""
    models = []
    for m in ollama.list().models:
        name = m.model
        if is_cloud_name(name) or not m.size or m.size < 100_000_000:  # cloud stubs are tiny
            continue
        try:
            details = info(name)
        except ModelChoiceError:
            continue
        if details["remote"] or "completion" not in details["capabilities"]:
            continue
        models.append({"name": name, "size_gb": round(m.size / 1e9, 1),
                       "parameters": details["parameters"], "quantization": details["quantization"]})
    return sorted(models, key=lambda m: -m["size_gb"])


def mac_memory_gb():
    try:
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30)
    except (ValueError, OSError, AttributeError):
        return None


def fit_warning(size_gb, memory_gb):
    """A warning if a model this size is too big for this Mac's memory, else ""."""
    if not memory_gb or not size_gb:
        return ""
    if size_gb > memory_gb * 0.75:
        return (f"This model ({size_gb} GB) is too large for this Mac's {memory_gb} GB of memory: it would run "
                "very slowly or fail. Choose a smaller one.")
    if size_gb > memory_gb * 0.5:
        return (f"This model ({size_gb} GB) uses most of this Mac's {memory_gb} GB of memory. Answers may be "
                "slow, especially with Deeper reasoning; close other apps while using it.")
    return ""


def pull(name):
    """Download a model into Ollama, yielding (status, fraction done or None).

    Only the model's name goes to ollama.com; no patient data is involved."""
    name = (name or "").strip()
    if not name:
        raise ModelChoiceError("Type the name of a model, e.g. from ollama.com/library.")
    if is_cloud_name(name):
        raise ModelChoiceError(f"{name} is an Ollama cloud model: it runs on ollama.com, not this Mac.")
    try:
        for update in ollama.pull(name, stream=True):
            # ollama-python yields ProgressResponse objects; model_dump() gives a plain dict.
            data = update.model_dump() if hasattr(update, "model_dump") else dict(update)
            total, completed = data.get("total"), data.get("completed")
            known = isinstance(total, (int, float)) and isinstance(completed, (int, float)) and total > 0
            yield data.get("status") or "", (min(completed / total, 1.0) if known else None)
    except ollama.ResponseError as e:
        raise ModelChoiceError(f"Couldn't download {name}: {e.error}") from e
    except httpx.HTTPError as e:
        raise ModelChoiceError(f"Ollama isn't responding, so {name} can't be downloaded ({e}).") from e
    _show.cache_clear()
