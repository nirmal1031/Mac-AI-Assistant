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
