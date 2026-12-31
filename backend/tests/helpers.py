"""Helpers shared by the tests of every platform."""

import time

import pytest

# The color of the window that red_window.py opens
RED = (255, 0, 0)


def wait_for(condition, timeout=10):
    """Return the condition's first truthy result, or fail after the timeout."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := condition():
            return result
        time.sleep(0.05)
    pytest.fail(f"Timed out after {timeout} seconds")


def middle_pixel(img):
    return img.getpixel((img.width // 2, img.height // 2))


def listed_ids(system):
    return [window.id for window in system.list_windows()]


def fail(message):
    """Return a replacement for a capture function that always raises."""

    def _fail(window_id):
        raise RuntimeError(message)

    return _fail
