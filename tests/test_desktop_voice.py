"""Voice input in the desktop app (found in user testing of v2.0.1).

Clicking the microphone in the app window showed "An error has occurred, please try again"
at once: pywebview's WKWebView doesn't expose navigator.mediaDevices unless its
mediaDevicesEnabled preference is on, and the app didn't declare microphone use to macOS.
Both live in files the tests can't run (a native window, a PyInstaller build), so these
check the code that sets them up. scripts/ has no live check: it needs a person to speak.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = (ROOT / "desktop.py").read_text()
BUILD = (ROOT / "build_app.py").read_text()


def test_window_enables_media_devices_before_loading_the_app():
    assert 'setValue_forKey_(True, "mediaDevicesEnabled")' in DESKTOP
    assert "webview.start(enable_microphone_then_load, window)" in DESKTOP
    # The preference must be on before the page loads, so the window must not open on the app URL.
    create = DESKTOP[DESKTOP.index("webview.create_window("):]
    create = create[:create.index(")")]
    assert "url=" not in create and "html=" in create
    load = DESKTOP[DESKTOP.index("def enable_microphone_then_load"):]
    assert load.index("mediaDevicesEnabled") < load.index("window.load_url(APP_URL)")


def test_app_url_stays_on_this_mac():
    assert 'APP_URL = "http://localhost:8501"' in DESKTOP


def test_build_declares_the_microphone_and_re_signs():
    assert 'info["NSMicrophoneUsageDescription"] = MICROPHONE_USAGE' in BUILD
    assert "never leaves this Mac" in BUILD
    # Signing comes after the Info.plist change (which breaks the old signature), with the
    # hardened runtime, and the entitlements must allow the microphone or the runtime blocks it.
    assert BUILD.index("info[\"NSMicrophoneUsageDescription\"]") < BUILD.index("codesign(APP, ENTITLEMENTS)")
    assert '"--options", "runtime"' in BUILD and '"--sign", IDENTITY or "-"' in BUILD
    assert '"codesign", "--verify", "--deep", "--strict"' in BUILD
    import plistlib
    from pathlib import Path
    entitlements = plistlib.loads((Path(__file__).resolve().parents[1] / "assets" / "MedAssist.entitlements").read_bytes())
    assert entitlements["com.apple.security.device.audio-input"] is True


def test_helper_processes_never_open_a_second_window():
    """Voice transcription starts multiprocessing's resource tracker, which in the bundle is a
    new copy of the app; without freeze_support() it opened a second MedAssist window."""
    entry = DESKTOP[DESKTOP.index('if __name__== "__main__":'):]
    assert entry.index("\n    run_multiprocessing_helper()\n") < entry.index("\n    multiprocessing.freeze_support()\n") \
        < entry.index("\n    main()")
    # And a copy started while the app is running leaves before doing anything else.
    body = DESKTOP[DESKTOP.index("def main ():"):]
    assert body.index("if app_already_running():") < body.index("os.environ[\"PATH\"]")


def test_only_the_exact_resource_tracker_command_runs_whatever_the_flags(monkeypatch):
    import multiprocessing.resource_tracker
    import re
    import sys
    calls = []
    monkeypatch.setattr(multiprocessing.resource_tracker, "main", calls.append)
    namespace = {"sys": sys, "re": re}  # one namespace, as in the real module
    exec(DESKTOP[DESKTOP.index("RESOURCE_TRACKER_COMMAND = "):DESKTOP.index("def enable_microphone_then_load")],
         namespace)
    helper = namespace["run_multiprocessing_helper"]
    for flags in ([], ["-B", "-s"], ["-I", "-S"]):
        monkeypatch.setattr(sys, "argv", ["MedAssist", *flags, "-c",
                                          "from multiprocessing.resource_tracker import main;main(7)"])
        try:
            helper()
        except SystemExit:
            pass
        else:
            raise AssertionError("the helper should exit")
    assert calls == [7, 7, 7]  # called directly with the pipe number; nothing executed
    # Anything else, including code tacked onto the command, carries on into the app untouched.
    for argv in (["MedAssist"], ["MedAssist", "-c"], ["MedAssist", "-c", "print('hello')"],
                 ["MedAssist", "-c", "from multiprocessing.resource_tracker import main;main(7); calls.append(0)"],
                 ["MedAssist", "-c", "from multiprocessing.resource_tracker import main;main(os.getpid())"]):
        monkeypatch.setattr(sys, "argv", argv)
        helper()
    assert calls == [7, 7, 7]


def test_startup_problems_are_shown_instead_of_hanging_or_crashing():
    assert "server_up = wait_for_server(" in DESKTOP and "html=STARTING_PAGE if server_up else SERVER_FAILED_PAGE" in DESKTOP
    assert "except OSError as e:" in DESKTOP[DESKTOP.index('["ollama", "serve"]') - 200:]
