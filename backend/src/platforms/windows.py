import ctypes
import logging
import threading

import cv2
import win32con
import win32gui
import win32ui
from PIL import Image
from windows_capture import Frame, InternalCaptureControl, WindowsCapture

from src.platforms.base import Window

logger = logging.getLogger(__name__)

# windows-capture 2.0.1 crashes the process if Windows unloads its COM runtime
# between two captures. This keeps the runtime loaded until the process exits.
ctypes.windll.ole32.CoIncrementMTAUsage(ctypes.byref(ctypes.c_void_p()))

# Per-monitor DPI aware, so window sizes are in real pixels for PrintWindow
ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))

# How long to wait for a window's first frame, in seconds
CAPTURE_TIMEOUT = 1.0

# PrintWindow flag that includes GPU-rendered content; missing from win32con
PW_RENDERFULLCONTENT = 2

# Windows that are never useful to capture — same exclusion list OBS uses internally
_EXCLUDED_CLASSES = {
    "Progman",  # desktop
    "WorkerW",  # desktop wallpaper worker
    "Shell_TrayWnd",  # taskbar
    "Shell_SecondaryTrayWnd",
    "DV2ControlHost",  # start menu host
    "MsgrIMEWindowClass",
    "SysShadow",
    "Button",
    "Windows.UI.Core.CoreWindow",  # UWP shell chrome (not the app itself)
    "ApplicationFrameWindow",  # UWP frame — the real content is a child
    "MSCTFIME UI",
    "IME",
}

_EXCLUDED_TITLE_PREFIXES = (
    "Default IME",
    "MSCTFIME",
)


def _capture_frame(hwnd: int) -> Image.Image:
    """Grab one frame. Raises if the window doesn't deliver one in time."""
    capture = WindowsCapture(
        window_hwnd=hwnd,
        draw_border=False,
        cursor_capture=False,
        dirty_region=False,
    )

    img = None
    done = threading.Event()

    @capture.event
    def on_frame_arrived(frame: Frame, capture_control: InternalCaptureControl):
        nonlocal img
        if done.is_set():
            return
        buffer = frame.convert_to_bgr().frame_buffer
        img = Image.fromarray(cv2.cvtColor(buffer, cv2.COLOR_BGR2RGB))
        done.set()
        capture_control.stop()

    @capture.event
    def on_closed():
        done.set()

    control = capture.start_free_threaded()
    if not done.wait(CAPTURE_TIMEOUT):
        control.stop()
    if img is None:
        raise RuntimeError("windows-capture didn't deliver a frame")
    return img


def _print_window(hwnd: int) -> Image.Image:
    """Ask the window to draw itself. Raises if it can't. Doesn't work for
    minimized windows, which only draw a small title bar."""
    # PrintWindow waits for the window to respond, so a frozen app would block us
    if ctypes.windll.user32.IsHungAppWindow(hwnd):
        raise RuntimeError("The window isn't responding")

    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    width, height = right - left, bottom - top

    window_dc = win32gui.GetWindowDC(hwnd)
    source_dc = win32ui.CreateDCFromHandle(window_dc)
    memory_dc = source_dc.CreateCompatibleDC()
    bitmap = win32ui.CreateBitmap()
    try:
        bitmap.CreateCompatibleBitmap(source_dc, width, height)
        memory_dc.SelectObject(bitmap)
        if not ctypes.windll.user32.PrintWindow(
            hwnd, memory_dc.GetSafeHdc(), PW_RENDERFULLCONTENT
        ):
            raise RuntimeError("PrintWindow failed")
        pixels = bitmap.GetBitmapBits(True)
        return Image.frombuffer("RGB", (width, height), pixels, "raw", "BGRX", 0, 1)
    finally:
        memory_dc.DeleteDC()
        source_dc.DeleteDC()
        win32gui.ReleaseDC(hwnd, window_dc)
        if bitmap.GetHandle():
            win32gui.DeleteObject(bitmap.GetHandle())


class WindowsWindowSystem:
    def list_windows(self) -> list[Window]:
        windows = []

        def _enum(hwnd, _):
            try:
                if self.is_capturable(hwnd):
                    title = win32gui.GetWindowText(hwnd).strip()
                    windows.append(Window(id=hwnd, title=title))
            except win32gui.error:
                # Most likely it closed while we were looking at it
                logger.warning("Skipped window %s", hwnd, exc_info=True)

        win32gui.EnumWindows(_enum, None)
        return windows

    def is_capturable(self, window_id: int) -> bool:
        """Mirrors OBS's window filter logic."""
        if not win32gui.IsWindowVisible(window_id):
            return False

        # Must have a non-empty title
        title = win32gui.GetWindowText(window_id).strip()
        if not title:
            return False

        if any(title.startswith(p) for p in _EXCLUDED_TITLE_PREFIXES):
            return False

        class_name = win32gui.GetClassName(window_id)
        if class_name in _EXCLUDED_CLASSES:
            return False

        # Must be a top-level window (no owner) — rules out tooltips, dropdowns, etc.
        if win32gui.GetWindow(window_id, win32con.GW_OWNER):
            return False

        # Must have WS_EX_APPWINDOW or lack WS_EX_TOOLWINDOW to appear in the taskbar
        ex_style = win32gui.GetWindowLong(window_id, win32con.GWL_EXSTYLE)
        is_tool = ex_style & win32con.WS_EX_TOOLWINDOW
        is_app = ex_style & win32con.WS_EX_APPWINDOW
        if is_tool and not is_app:
            return False

        # Must have non-zero area
        left, top, right, bottom = win32gui.GetWindowRect(window_id)
        return not (right - left <= 0 or bottom - top <= 0)

    def grab(self, window_id: int) -> Image.Image | None:
        # Windows doesn't draw minimized windows, so there is nothing to capture
        if win32gui.IsIconic(window_id):
            return None

        try:
            return _capture_frame(window_id)
        except Exception:
            logger.warning(
                "windows-capture failed for window %s, falling back to PrintWindow",
                window_id,
                exc_info=True,
            )
        return _print_window(window_id)
