import multiprocessing
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
import webview
import streamlit.web.bootstrap as bootstrap

from medassist import config


APP_URL = "http://localhost:8501"

# The exact command Python's multiprocessing runs in a new copy of the program to start its
# resource tracker (voice transcription starts one). In the bundled app that copy is MedAssist
# itself. Only this exact form is accepted, and its one number is the only input used.
RESOURCE_TRACKER_COMMAND = re.compile(r"from multiprocessing\.resource_tracker import main;main\((\d+)\)")


def run_multiprocessing_helper():
    """If this process is multiprocessing's resource tracker, run it and exit, never opening the app.

    PyInstaller's freeze_support() does this too, but only when the helper's interpreter flags
    match its expectations exactly; this check doesn't depend on them. Nothing from the command
    line is executed: the tracker is called directly with the pipe number Python passed.
    """
    if "-c" not in sys.argv:
        return
    position = sys.argv.index("-c")
    command = sys.argv[position + 1] if position + 1 < len(sys.argv) else ""
    match = RESOURCE_TRACKER_COMMAND.fullmatch(command)
    if match:
        from multiprocessing.resource_tracker import main as resource_tracker
        resource_tracker(int(match.group(1)))
        sys.exit()


def enable_microphone_then_load(window):
    """Turn on navigator.mediaDevices in the window's WKWebView, then load the app.

    WKWebView hides mediaDevices unless its (private) mediaDevicesEnabled preference is on, so
    Streamlit's voice recorder failed at once with "An error has occurred" (found in user
    testing of v2.0.1). The preference has to be set before the page loads, so the window
    opens on a placeholder and loads the app afterwards. WebKit still asks the user before each
    session's first recording, and macOS asks once for the app (NSMicrophoneUsageDescription,
    added to Info.plist by build_app.py).
    """
    if sys.platform == "darwin":
        from PyObjCTools import AppHelper
        from webview.platforms.cocoa import BrowserView

        done = threading.Event()

        def enable():
            try:
                view = BrowserView.instances[window.uid].webview
                view.configuration().preferences().setValue_forKey_(True, "mediaDevicesEnabled")
            except Exception as e:  # keep the app usable without voice rather than not at all
                print(f"Could not enable the microphone in the window: {e}")
            finally:
                done.set()

        AppHelper.callAfter(enable)
        done.wait(5)
    window.load_url(APP_URL)


def get_resource_path(relative_path):
    # Get absolute path to resource, work for dev and for PyInstaller bundle.

    if hasattr(sys, '_MEIPASS'):
        return os.path.join(sys._MEIPASS, relative_path)
    return os.path.join(os.path.abspath("."), relative_path)


def is_ollama_running():
    # check if local ollama API server is active on port 11434.
    try:
        urllib.request.urlopen("http://localhost:11434/", timeout=1)
        return True
    except Exception:
        return False


def wait_for_server(url, timeout=15):
    # Polls local web server until port 8501 responds.
    start_time = time.time()
    while time.time() - start_time < timeout:
        try:
            urllib.request.urlopen(url, timeout=1)
            return True
        except Exception:
            time.sleep(0.5)
    return False


PRIVACY_OPTIONS = {
    "browser.gatherUsageStats": False,
    "client.disableDataExport": True,
    "client.toolbarMode": "minimal",
}


def run_streamlit():
    # Runs Streamlit using internal bootstrap without CLI sys.exit triggers.
    app_script_path = get_resource_path("app.py")

    # Bypass signal handler setup to allow Streamlit execution in background thread
    bootstrap._set_up_signal_handler = lambda server: None
    
    flag_options = {
        "server.headless": True,
        "server.port": 8501,
        "server.address": "127.0.0.1",
        "global.developmentMode": False,
        # Same privacy settings as .streamlit/config.toml, which the bundled app doesn't read:
        # no usage statistics leave the Mac, and tables have no unaudited CSV download.
        **PRIVACY_OPTIONS,
        "_is_running_with_streamlit": True
    }
    
    bootstrap.load_config_options(flag_options=flag_options)
    bootstrap.run(app_script_path, False, [], flag_options)

STARTING_PAGE = "<p style='font-family: -apple-system; margin: 2em'>Starting MedAssist…</p>"
SERVER_FAILED_PAGE = ("<div style='font-family: -apple-system; margin: 2em'><h3>MedAssist couldn't start</h3>"
                      "<p>Its internal server didn't respond within 15 seconds. Quit MedAssist and open it "
                      "again. If this keeps happening, restart the Mac.</p></div>")


def app_already_running():
    """True if a MedAssist server already answers on this Mac's port 8501."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:8501/_stcore/health", timeout=1) as response:
            return response.status == 200
    except Exception:
        return False


def main ():
    # One MedAssist at a time. A copy started while one is running would only open a second
    # window on the same server (see freeze_support below), so it leaves instead.
    if app_already_running():
        print("MedAssist is already running; not opening a second window.")
        return

    # Ensure Homebrew binary path is available to Python subprocesses
    os.environ["PATH"] = f"/opt/homebrew/bin:/usr/local/bin:{os.environ.get('PATH', '')}"

    ollama_process = None
    we_started_ollama = False

    # Start Ollama if it is not currently running
    if not is_ollama_running():
        print("starting Ollama background service...")
        try:
            ollama_process = subprocess.Popen(
                ["ollama", "serve"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
            we_started_ollama = True
        except OSError as e:
            # Not installed or not runnable: open the app anyway; its pages explain that the
            # model isn't available, which is clearer than an app that never opens.
            print(f"Could not start Ollama ({e}); continuing without it.")

        # Wait up to 10 seconds for Ollama API to accept connections
        for _ in range(10):
            if is_ollama_running():
                break
            time.sleep(1)


    # Launch Streamlit in a background daemon thread (no sub-processes spawned)
    st_thread = threading.Thread(target=run_streamlit, daemon=True)
    st_thread.start()    

    # Wait for Streamlit server port to become active before opening window
    print("Waiting for local server on port 8501...")
    server_up = wait_for_server("http://127.0.0.1:8501")

    # allow server time to initialize
    time.sleep(2)

    # Let the PDF, JSON and CSV download buttons save files (pywebview blocks downloads by default).
    webview.settings["ALLOW_DOWNLOADS"] = True

    # create standalone macod desktop window
    window = webview.create_window(
        title=config.APP_NAME,
        html=STARTING_PAGE if server_up else SERVER_FAILED_PAGE,
        width=1200,
        height=800,
        resizable=True
    )

    # start webview loop (blocks until window is closed); the app page loads once the
    # microphone is enabled. If the server never started, the window explains instead of
    # waiting on "Starting MedAssist…" for ever.
    if server_up:
        webview.start(enable_microphone_then_load, window)
    else:
        webview.start()

    # Process Cleanup on App Exit
    print("Closing app and terminating backgroung processes....")
    # Terminate Ollama daemon ONLY if this application started it
    if we_started_ollama and ollama_process:
        ollama_process.terminate()

if __name__== "__main__":
    # In the bundled app, Python's helper processes (e.g. multiprocessing's resource tracker,
    # which voice transcription starts) are new copies of this executable. freeze_support()
    # lets PyInstaller run the helper's code and exit; without it the copy ran main() and
    # opened a second MedAssist window after every recording (found in testing of v2.3.0).
    run_multiprocessing_helper()
    multiprocessing.freeze_support()
    main()