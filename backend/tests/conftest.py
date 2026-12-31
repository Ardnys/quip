"""Fixtures shared by the tests of every platform."""

import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from src.platforms import get_window_system
from tests.helpers import wait_for


@pytest.fixture
def system():
    """The window system of the platform the tests are running on."""
    return get_window_system()


@pytest.fixture
def red_window(system):
    """Open a red window in another process and return its window ID."""
    title = f"quip-test-{uuid.uuid4().hex}"
    script = Path(__file__).with_name("red_window.py")
    process = subprocess.Popen([sys.executable, script, title])
    try:
        yield wait_for(
            lambda: next(
                (w.id for w in system.list_windows() if w.title == title), None
            )
        )
    finally:
        process.terminate()
        process.wait()
