from dataclasses import dataclass
from typing import Protocol

from PIL import Image


@dataclass(frozen=True)
class Window:
    id: int  # HWND on Windows, window ID on X11
    title: str


class WindowSystem(Protocol):
    def list_windows(self) -> list[Window]:
        """Return the windows that can be captured."""
        ...

    def is_capturable(self, window_id: int) -> bool:
        """Whether the window exists and is one that list_windows would return."""
        ...

    def grab(self, window_id: int) -> Image.Image | None:
        """Return a picture of the window, or None if there is nothing to capture,
        such as when it's minimized. Raises if capturing fails."""
        ...
