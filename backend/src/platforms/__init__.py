import sys

from src.platforms.base import WindowSystem


def get_window_system() -> WindowSystem:
    """Return the window system for the platform we're running on.

    Raises NotImplementedError if quip doesn't support it yet.
    """
    if sys.platform == "win32":
        # Only import this on Windows; its dependencies don't exist elsewhere
        from src.platforms.windows import WindowsWindowSystem

        return WindowsWindowSystem()

    raise NotImplementedError(f"quip doesn't support {sys.platform} yet")
