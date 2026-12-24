import importlib.util
import plistlib
import subprocess
from PyInstaller.utils.hooks import collect_all, collect_submodules

# Automatically collect all data, binaries, and hidden imports for streamlit
datas, binaries, hiddenimports = collect_all('streamlit')

# On-device voice transcription: mlx ships Metal kernels as data files, so collect it whole.
# mlx-whisper is installed only on Apple Silicon; elsewhere the app builds without voice input.
for package in ('mlx', 'mlx_whisper'):
    if importlib.util.find_spec(package) is None:
        print(f"{package} not installed: building without on-device voice transcription")
        continue
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

# Patient database: SQLCipher is a compiled extension, and keyring finds its macOS Keychain
# backend through package metadata, so both are collected whole (metadata included).
# argon2 (password hashing) calls into compiled code through cffi.
for package in ('sqlcipher3', 'keyring', 'argon2', '_argon2_cffi_bindings'):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden
hiddenimports += ['keyring.backends.macOS', '_cffi_backend']

# Health report PDFs: fpdf2 ships font data, and fontTools (used to embed fonts) imports its
# font-table modules by name at runtime, so PyInstaller can't find them on its own.
pkg_datas, pkg_binaries, pkg_hidden = collect_all('fpdf')
datas += pkg_datas
binaries += pkg_binaries
hiddenimports += pkg_hidden + collect_submodules('fontTools.ttLib.tables') + ['fontTools.subset', 'altair']

# Exercise pictures are drawn with Pillow: ImageDraw, and ImageFont's built-in scalable font, which
# needs the FreeType extension. The exercise chart reads clinicians' photos with ImageOps.
hiddenimports += ['PIL.Image', 'PIL.ImageDraw', 'PIL.ImageFont', 'PIL.ImageOps', 'PIL._imagingft']

# Additional hidden imports required for runtime
hiddenimports.extend([
    'streamlit.web.bootstrap',
    'streamlit.runtime.scriptrunner.magic_funcs',
    'streamlit.runtime',
    'ollama',
    'webview',
])

cli_datas = [f"--add-data={src}:{dst}" for src, dst in datas]
cli_datas += [f"--add-binary={src}:{dst}" for src, dst in binaries]
cli_hidden = [f"--hidden-import={mod}" for mod in hiddenimports]

# Streamlit runs app.py and the medassist pages as scripts, so they are bundled as
# source files, not analysed imports. Third-party modules they import must be listed
# in hiddenimports above.
cli_datas.append("--add-data=app.py:.")
cli_datas.append("--add-data=medassist:medassist")

pyinstaller_cmd = [
    "pyinstaller",
    "--noconfirm",
    "--onedir",
    "--windowed",
    "--name=MedAssist",
    "--icon=assets/MedAssist.icns",  # drawn by scripts/make_icon.py
    *cli_datas,
    *cli_hidden,
    "--copy-metadata=streamlit",
    # mlx_whisper only uses torch in its model-conversion tool, never for transcription.
    "--exclude-module=torch",
    "--exclude-module=mlx_whisper.torch_whisper",
    "desktop.py"
]

APP = "dist/MedAssist.app"
# Shown when macOS asks for the microphone. Without it macOS refuses microphone access (or
# closes the app), so voice input can't record.
MICROPHONE_USAGE = ("MedAssist records the symptoms you dictate on the Symptom Check page and "
                    "transcribes them on this Mac. The audio never leaves this Mac.")

print("Building macOS App Bundle with PyInstaller...")
subprocess.run(pyinstaller_cmd, check=True)

with open(f"{APP}/Contents/Info.plist", "rb") as f:
    info = plistlib.load(f)
info["NSMicrophoneUsageDescription"] = MICROPHONE_USAGE
with open(f"{APP}/Contents/Info.plist", "wb") as f:
    plistlib.dump(info, f)
# Changing Info.plist breaks PyInstaller's ad-hoc signature, and Apple Silicon won't run an app
# whose signature doesn't match, so sign it again (ad hoc: still not an Apple Developer ID).
subprocess.run(["codesign", "--force", "--sign", "-", APP], check=True)
subprocess.run(["codesign", "--verify", "--strict", APP], check=True)
print(f"\nBuild completed successfully! Bundle located in {APP}")
