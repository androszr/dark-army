"""The phone app's test host: under XCTest the real launch never runs.

`ios/BobPhone/BobPhoneApp.swift` carries `@main` on `BobPhoneLaunch`, which
starts `PhoneTestHostApp` (one window scene, nothing else) when
`PhoneTestHost.isTesting` and `BobPhoneApp` otherwise. The detection mirrors
the panel's `PanelStateDirectory.isTesting` probe for probe, so the two
clients cannot disagree on what a test process is. The XCTest twin
(`PhoneTestHostTests`, in `DecryptFeedbackTests.swift`) proves the real
app's delegate adaptor did not run.
"""
from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "ios" / "BobPhone" / "BobPhoneApp.swift"
PANEL = ROOT / "panel" / "Sources" / "BobPanel" / "StateDirectory.swift"
TWIN = ROOT / "ios" / "BobPhoneTests" / "DecryptFeedbackTests.swift"

PROBES = (
    'NSClassFromString("XCTestCase") != nil',
    'env["XCTestConfigurationFilePath"] != nil',
    'env["XCTestSessionIdentifier"] != nil',
    'env["XCTestBundlePath"] != nil',
)


def _block(text: str, header: str) -> str:
    start = text.index(header)
    depth = 0
    for i, ch in enumerate(text[start:], start):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    raise AssertionError(f"unterminated {header}")


def test_the_phone_probes_what_the_panel_probes():
    panel = _block(PANEL.read_text(), "enum PanelStateDirectory {")
    phone = _block(APP.read_text(), "enum PhoneTestHost {")
    for probe in PROBES:
        assert probe in panel, probe
        assert probe in phone, probe


def test_main_sits_on_the_launch_enum_once():
    text = APP.read_text()
    assert len(re.findall(r"^@main\b", text, re.M)) == 1
    assert re.search(r"^@main\nenum BobPhoneLaunch \{", text, re.M)
    assert re.search(r"^struct BobPhoneApp: App \{", text, re.M)


def test_only_the_launch_enum_starts_the_real_app():
    text = APP.read_text()
    launch = _block(text, "enum BobPhoneLaunch {")
    assert text.count("BobPhoneApp.main()") == 1
    assert "BobPhoneApp.main()" in launch
    assert "PhoneTestHostApp.main()" in launch
    assert re.search(r"if PhoneTestHost\.isTesting \{\s*PhoneTestHostApp\.main\(\)\s*\}"
                     r" else \{\s*BobPhoneApp\.main\(\)\s*\}", launch)


def test_the_test_host_app_is_one_bare_window():
    host = _block(APP.read_text(), "struct PhoneTestHostApp: App {")
    assert "WindowGroup" in host
    for live in ("@StateObject", "@UIApplicationDelegateAdaptor", "PhoneClient",
                 "LockGate", "PushRegistrar"):
        assert live not in host, live


def test_the_xctest_twin_checks_the_delegate():
    twin = TWIN.read_text()
    assert "final class PhoneTestHostTests: XCTestCase" in twin
    assert "PhoneTestHost.isTesting" in twin
    assert "UIApplication.shared.delegate is PushDelegate" in twin
