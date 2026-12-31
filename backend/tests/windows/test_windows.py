"""Tests the Windows platform code against a real window."""

import sys

import pytest

from tests.helpers import RED, fail, listed_ids, middle_pixel, wait_for

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")

# The mark only skips the tests. These imports would still fail on other systems.
if sys.platform == "win32":
    import win32con
    import win32gui

    from src.platforms import windows


def test_capture_frame(red_window):
    assert middle_pixel(windows._capture_frame(red_window)) == RED


def test_print_window(red_window):
    assert middle_pixel(windows._print_window(red_window)) == RED


def test_grab_uses_windows_capture(system, red_window, monkeypatch):
    monkeypatch.setattr(windows, "_print_window", fail("fallback was used"))

    assert middle_pixel(system.grab(red_window)) == RED


def test_grab_falls_back_to_print_window(system, red_window, monkeypatch, caplog):
    monkeypatch.setattr(windows, "_capture_frame", fail("capture is broken"))

    assert middle_pixel(system.grab(red_window)) == RED
    # The fallback has to be visible, or nobody notices that capture is broken
    assert "falling back to PrintWindow" in caplog.text
    assert "capture is broken" in caplog.text


def test_grab_raises_when_both_fail(system, red_window, monkeypatch, caplog):
    monkeypatch.setattr(windows, "_capture_frame", fail("capture is broken"))
    monkeypatch.setattr(windows, "_print_window", fail("fallback is broken"))

    with pytest.raises(RuntimeError, match="fallback is broken"):
        system.grab(red_window)
    assert "capture is broken" in caplog.text


def test_minimized_window(system, red_window):
    win32gui.ShowWindow(red_window, win32con.SW_MINIMIZE)
    wait_for(lambda: win32gui.IsIconic(red_window))

    assert red_window in listed_ids(system)
    assert system.grab(red_window) is None


def test_closed_window(system, red_window):
    assert system.is_capturable(red_window)

    win32gui.PostMessage(red_window, win32con.WM_CLOSE, 0, 0)
    wait_for(lambda: not win32gui.IsWindow(red_window))

    assert not system.is_capturable(red_window)
    assert red_window not in listed_ids(system)
