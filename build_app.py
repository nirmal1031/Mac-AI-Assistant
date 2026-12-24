"""Build dist/MedAssist.app with PyInstaller, then sign it.

Signing: with no settings the app gets an ad-hoc signature (runs on this Mac; other Macs warn
that the developer can't be verified). To sign it for distribution with your Apple Developer ID
and have Apple notarize it, set:

  MEDASSIST_SIGN_IDENTITY   e.g. "Developer ID Application: Your Name (TEAMID)"
                            (see: security find-identity -v -p codesigning)
  MEDASSIST_NOTARY_PROFILE  a notarytool keychain profile, created once with
                            xcrun notarytool store-credentials PROFILE --apple-id ... --team-id ...

Either way every binary is signed with the hardened runtime and assets/MedAssist.entitlements,
so an ad-hoc build behaves like a notarized one. `python build_app.py --dmg` also makes
dist/MedAssist-Installer.dmg (signed and notarized too when the settings are present).
"""

import importlib.util
import os
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path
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

# --- Signing ------------------------------------------------------------------------------
# Changing Info.plist breaks PyInstaller's signature, and Apple Silicon won't run an app whose
# signature doesn't match, so everything is signed again here, inside out: each library and
# executable first, then the app with its entitlements.
IDENTITY = os.environ.get("MEDASSIST_SIGN_IDENTITY", "").strip()
NOTARY_PROFILE = os.environ.get("MEDASSIST_NOTARY_PROFILE", "").strip()
ENTITLEMENTS = "assets/MedAssist.entitlements"
MACHO_MAGIC = {b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"}


def codesign(path, entitlements=None):
    command = ["codesign", "--force", "--options", "runtime", "--sign", IDENTITY or "-"]
    if IDENTITY:
        command.append("--timestamp")  # Apple's notary service requires a secure timestamp
    if entitlements:
        command += ["--entitlements", entitlements]
    subprocess.run(command + [str(path)], check=True, capture_output=True)


def is_macho(path):
    try:
        with open(path, "rb") as f:
            return f.read(4) in MACHO_MAGIC
    except OSError:
        return False


def notarize(path):
    """Send ``path`` (a zip or DMG) to Apple's notary service and wait for the verdict."""
    print(f"Notarizing {path} with Apple (this takes a few minutes)...")
    subprocess.run(["xcrun", "notarytool", "submit", str(path), "--keychain-profile", NOTARY_PROFILE, "--wait"],
                   check=True)


contents = Path(APP) / "Contents"
nested = [p for p in contents.rglob("*") if p.is_file() and not p.is_symlink() and is_macho(p)
          and p != contents / "MacOS" / "MedAssist"]
# Deepest first, so a library is signed before anything that contains it.
for path in sorted(nested, key=lambda p: len(p.parts), reverse=True):
    codesign(path)
codesign(APP, ENTITLEMENTS)
subprocess.run(["codesign", "--verify", "--deep", "--strict", APP], check=True)
print(f"Signed {len(nested) + 1} binaries " + (f"with {IDENTITY}" if IDENTITY else "ad hoc (no Developer ID set)"))

if IDENTITY and NOTARY_PROFILE:
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "MedAssist.zip"
        subprocess.run(["ditto", "-c", "-k", "--keepParent", APP, str(archive)], check=True)
        notarize(archive)
    subprocess.run(["xcrun", "stapler", "staple", APP], check=True)  # works offline from now on
    subprocess.run(["spctl", "--assess", "--type", "execute", "--verbose", APP], check=True)
elif IDENTITY:
    print("MEDASSIST_NOTARY_PROFILE isn't set, so the app was signed but not notarized.")

if "--dmg" in sys.argv:
    dmg = Path("dist/MedAssist-Installer.dmg")
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "MedAssist"
        stage.mkdir()
        subprocess.run(["ditto", APP, str(stage / "MedAssist.app")], check=True)
        (stage / "Applications").symlink_to("/Applications")
        dmg.unlink(missing_ok=True)
        subprocess.run(["hdiutil", "create", "-volname", "MedAssist", "-srcfolder", str(stage), "-ov",
                        "-format", "UDZO", "-imagekey", "zlib-level=9", str(dmg)], check=True, capture_output=True)
    if IDENTITY:
        subprocess.run(["codesign", "--force", "--timestamp", "--sign", IDENTITY, str(dmg)], check=True)
        if NOTARY_PROFILE:
            notarize(dmg)
            subprocess.run(["xcrun", "stapler", "staple", str(dmg)], check=True)
    print(f"Installer: {dmg}")

print(f"\nBuild completed successfully! Bundle located in {APP}")
