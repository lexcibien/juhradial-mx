#!/usr/bin/env python3
"""The Devices card follows the keyboard live: KeyboardBatteryChanged from
the daemon (sent when a key press re-links the MX Keys S) marks it awake with
the fresh battery, and the last reading stays on screen while it is parked.

Run: QT_QPA_PLATFORM=offscreen python3 -m pytest tests/test_keyboard_live.py -q
"""

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtDBus")

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.fspath(REPO_ROOT / "settings-qt"))

from PyQt6.QtGui import QGuiApplication  # noqa: E402

_qt_app = QGuiApplication.instance() or QGuiApplication([])
assert _qt_app is not None

import bridge.backend as bk  # noqa: E402


@pytest.fixture
def backend(tmp_path, monkeypatch):
    monkeypatch.setattr(bk, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(bk, "CONFIG", tmp_path / "config.json")
    monkeypatch.setattr(bk, "PROFILES", tmp_path / "profiles.json")
    monkeypatch.setattr(bk, "AUTOSTART", tmp_path / "autostart" / "juhradial-mx.desktop")
    monkeypatch.setattr(bk.Backend, "_installed_launcher", staticmethod(lambda: None))
    monkeypatch.setattr(bk.Backend, "_app_display_name", staticmethod(lambda app: app.title()))
    b = bk.Backend()
    b.daemon.call_async = lambda *a, **k: None
    return b


def _kb_updates(backend):
    seen = []
    backend.keyboardInfoReady.connect(lambda info: seen.append(dict(info)))
    return seen


def test_keyboard_battery_push_marks_the_keyboard_awake(backend):
    backend.setLocal("keyboard.mx_keys.enabled", True)
    seen = _kb_updates(backend)
    # the page opened while the radio was parked
    asleep = backend._keyboard_info([0, False], [True], [["30", "31"]])
    backend._kb_info = asleep
    assert asleep["sleeping"] and asleep["present"]
    backend.daemon.keyboardBatteryChanged.emit(88, False)
    assert seen[-1]["sleeping"] is False and seen[-1]["battery"] == 88
    assert seen[-1]["present"] and seen[-1]["keyCount"] == 2 and seen[-1]["enabled"]
    # parked again on the next page open: the last reading is kept for display
    again = backend._keyboard_info([0, False], [True], [[]])
    assert again["sleeping"] and again["lastBattery"] == 88


def test_keyboard_battery_push_ignores_empty_readings(backend):
    seen = _kb_updates(backend)
    backend.daemon.keyboardBatteryChanged.emit(0, False)
    assert seen == []


def test_keyboard_battery_signal_is_subscribed_with_an_empty_service_name():
    src = (REPO_ROOT / "settings-qt" / "bridge" / "backend.py").read_text(encoding="utf-8")
    assert 'self._bus.connect("", OBJ_PATH, IFACE, "KeyboardBatteryChanged", self._on_kb_battery)' in src


def test_backlight_keys_move_the_card_without_a_read(backend):
    seen = _kb_updates(backend)
    backend.daemon.keyboardBacklightChanged.emit(3, 8, 4)
    assert seen == []  # nothing shown yet: the next full read brings it
    backend._kb_info = {"present": True, "backlight": {"ok": True, "level": 7, "levels": 8, "percent": 100}}
    backend.daemon.keyboardBacklightChanged.emit(3, 8, 4)
    light = seen[-1]["backlight"]
    assert (light["level"], light["levels"], light["percent"], light["status"]) == (3, 8, 43, 4)
    src = (REPO_ROOT / "settings-qt" / "bridge" / "backend.py").read_text(encoding="utf-8")
    assert 'self._bus.connect("", OBJ_PATH, IFACE, "KeyboardBacklightChanged", self._on_kb_backlight)' in src


def test_keyboard_selection_waits_for_reload_and_drops_old_reads(backend, monkeypatch):
    backend.setLocal("keyboard.mx_keys.enabled", True)
    seen = _kb_updates(backend)
    replies = {
        "ListKeyboardTargets": [[("bolt", 1, 0xB378, "MX KEYS S"), ("bolt", 3, 0xB366, "MX MCHNCL")]],
        "GetKeyboardBattery": [55, False],
        "GetKeyboardPaired": [True],
        "ListKeyboardKeys": [[]],
        "GetKeyboardBacklight": [True, True, 1, 4, 8, 2, True, 15, 30, 300],
        "GetKeyboardBacklightCapabilities": [False, False, True],
        "GetKeyboardActiveSlot": ["/dev/hidraw2", 1],
    }
    pending = []
    calls = []

    def call(method, callback, *args):
        calls.append(method)
        if method == "ReloadConfig":
            pending.append(callback)
        else:
            callback(replies[method])

    monkeypatch.setattr(backend.daemon, "call_then", call)
    backend.requestKeyboardInfo()
    mechanical = seen[-1]["targets"][2]
    assert mechanical["name"] == "MX Mechanical"
    assert seen[-1]["backlight"]["durationsSupported"]
    assert not seen[-1]["backlight"]["manualSupported"]
    assert not seen[-1]["backlight"]["brightnessSupported"]

    old_battery = []
    monkeypatch.setattr(backend.daemon, "call_then",
                        lambda method, callback, *args: old_battery.append(callback)
                        if method == "GetKeyboardBattery" else call(method, callback, *args))
    backend.requestKeyboardInfo()
    backend.setKeyboardTarget(mechanical["id"])
    assert backend.get("keyboard.mx_keys.target") == {"receiver_id": "bolt", "slot": 3, "wpid": 0xB366}
    assert seen[-1]["pending"] and seen[-1]["switching"] and seen[-1]["lastBattery"] == 0
    old_battery.pop()([95, False])
    backend.daemon.keyboardBatteryChanged.emit(95, False)
    backend.setKeyboardBacklight(20)
    backend.requestKeyboardInfo()
    assert calls[-1] == "ReloadConfig"
    assert seen[-1]["battery"] == 0

    monkeypatch.setattr(backend.daemon, "call_then", call)
    pending.pop()([])
    assert seen[-1]["targetName"] == "MX Mechanical"
    assert seen[-1]["battery"] == 55 and not seen[-1]["switching"]
    assert seen[-1]["targetId"] == mechanical["id"]
    backend.daemon.keyboardBatteryChanged.emit(99, False)
    assert seen[-1]["battery"] == 55

    replies["ListKeyboardTargets"] = [[("bolt", 1, 0xB378, "MX KEYS S")]]
    calls.clear()
    backend.requestKeyboardInfo()
    assert calls == ["ListKeyboardTargets"]
    assert not seen[-1]["present"] and not seen[-1]["backlight"]["ok"]
    assert seen[-1]["targets"][-1]["id"] == mechanical["id"]


def test_legacy_keyboard_controls_remain_available(backend, monkeypatch):
    seen = _kb_updates(backend)
    replies = {
        "GetKeyboardBattery": [88, False],
        "GetKeyboardPaired": [True],
        "ListKeyboardKeys": [[]],
        "GetKeyboardBacklight": [True, True, 3, 7, 8, 5, True, 15, 30, 300],
    }
    monkeypatch.setattr(backend.daemon, "call_then", lambda method, cb: cb(replies.get(method)))
    backend.requestKeyboardInfo()
    assert not seen[-1]["selectionSupported"]
    assert seen[-1]["backlight"]["manualSupported"]
    assert seen[-1]["backlight"]["brightnessSupported"]
    assert seen[-1]["backlight"]["durationsSupported"]


def test_live_read_recovers_without_an_event_and_uses_the_active_slot(backend, monkeypatch):
    backend.setLocal("keyboard.mx_keys.enabled", True)
    seen = _kb_updates(backend)
    replies = {
        "ListKeyboardTargets": [[("bolt", 1, 0xB378, "MX KEYS S"), ("bolt", 3, 0xB366, "MX MCHNCL")]],
        "GetKeyboardBattery": [0, False],
        "GetKeyboardPaired": [True],
        "GetKeyboardActiveSlot": ["/dev/hidraw2", 1],
    }
    calls = []

    def call(method, callback):
        calls.append(method)
        callback(replies.get(method))

    monkeypatch.setattr(backend.daemon, "call_then", call)
    backend.requestKeyboardInfo()
    assert seen[-1]["sleeping"] and seen[-1]["activeSlot"] == 1

    replies.update(GetKeyboardBattery=[55, False], GetKeyboardActiveSlot=["/dev/hidraw2", 3],
                   GetKeyboardBacklight=[True, True, 1, 6, 8, 4, True, 15, 30, 300],
                   GetKeyboardBacklightCapabilities=[True, True, True])
    calls.clear()
    backend.refreshKeyboardLive()
    assert "ListKeyboardTargets" not in calls
    assert not seen[-1]["sleeping"] and seen[-1]["activeSlot"] == 3
    assert seen[-1]["battery"] == 55 and seen[-1]["backlight"]["level"] == 6


def test_keyboard_selection_retry_after_failed_reload(backend, monkeypatch):
    seen = _kb_updates(backend)
    reloads = []
    calls = []

    def call(method, callback, *args):
        calls.append(method)
        if method == "ReloadConfig":
            reloads.append(callback)
        elif method == "ListKeyboardTargets":
            callback([[("bolt", 3, 0xB366, "MX MCHNCL")]])
        else:
            callback(None)

    monkeypatch.setattr(backend.daemon, "call_then", call)
    backend.requestKeyboardInfo()
    target_id = seen[-1]["targets"][1]["id"]
    backend.setKeyboardTarget(target_id)
    calls.clear()
    reloads.pop()(None)
    assert seen[-1]["reloadFailed"] and seen[-1]["targetId"] == target_id
    backend.setKeyboardBacklight(20)
    assert calls == ["ListKeyboardTargets"]
    backend.requestKeyboardInfo()
    assert seen[-1]["switching"] and calls[-1] == "ReloadConfig"
    reloads.pop()([])
    assert not seen[-1]["reloadFailed"] and seen[-1]["targetId"] == target_id
