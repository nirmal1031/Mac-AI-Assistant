import os
import subprocess
import sys
from PyInstaller.utils.hooks import collect_all

# Automatically collect all data, binaries, and hidden imports for streamlit
datas, binaries, hiddenimports = collect_all('streamlit')

# Additional hidden imports required for runtime
hiddenimports.extend([
    'streamlit.web.bootstrap',
    'streamlit.runtime.scriptrunner.magic_funcs',
    'streamlit.runtime',
    'ollama',
    'webview',
])

cli_datas = [f"--add-data={src}:{dst}" for src, dst in datas]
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
    "--name=AIAssistant",
    *cli_datas,
    *cli_hidden,
    "--copy-metadata=streamlit",
    "desktop.py"
]

print("Building macOS App Bundle with PyInstaller...")
subprocess.run(pyinstaller_cmd, check=True)
print("\nBuild completed successfully! Bundle located in dist/AIAssistant.app")