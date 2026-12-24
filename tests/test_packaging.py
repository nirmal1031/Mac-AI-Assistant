"""The bundled app must include every third-party package the pages import.

build_app.py bundles app.py and medassist/ as data files, so PyInstaller never sees their
imports: a package they use that build_app.py doesn't name is missing from MedAssist.app and
the page crashes there, while every test here still passes.
"""

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = (ROOT / "build_app.py").read_text()

# Packages PyInstaller finds through one that build_app.py names.
COMES_WITH = {
    "numpy": "streamlit", "pandas": "streamlit", "altair": "streamlit",
    "httpx": "ollama", "pydantic": "ollama",
    "huggingface_hub": "mlx_whisper",
}


def third_party_imports():
    found = {}
    for path in [ROOT / "app.py", *sorted((ROOT / "medassist").rglob("*.py"))]:
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            for name in names:
                top = name.split(".")[0]
                if top not in sys.stdlib_module_names and top != "medassist":
                    found.setdefault(top, set()).add(name)
    return found


def named_in_build(module):
    return f"'{module}'" in BUILD or f"'{module}." in BUILD


def test_every_third_party_import_is_bundled():
    missing = []
    for top, modules in third_party_imports().items():
        carrier = COMES_WITH.get(top, top)
        if not named_in_build(carrier):
            missing.append(top)
    assert not missing, f"Add these to build_app.py (hiddenimports or collect_all): {missing}"


def test_pillow_modules_used_for_exercise_pictures_are_bundled():
    # Streamlit pulls in PIL.Image, but not the drawing, font and photo modules (or FreeType).
    used = third_party_imports()["PIL"]
    assert used >= {"PIL"}
    for module in ("PIL.ImageDraw", "PIL.ImageFont", "PIL.ImageOps", "PIL._imagingft"):
        assert f"'{module}'" in BUILD, module
