import base64
import ctypes
import json
import sys
import threading
from io import BytesIO

import cv2
import win32con
import win32gui
import win32process
import win32ui
from PIL import Image
from windows_capture import Frame, InternalCaptureControl, WindowsCapture

# windows-capture 2.0.1 crashes the process if Windows unloads its COM runtime
# between two captures. This keeps the runtime loaded until the process exits.
ctypes.windll.ole32.CoIncrementMTAUsage(ctypes.byref(ctypes.c_void_p()))

# Per-monitor DPI aware, so window sizes are in real pixels for PrintWindow
ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))

# optional redaction dependency
try:
    from presidio_image_redactor import ImageRedactorEngine

    REDACT = True
except ImportError:
    ImageRedactorEngine = None
    REDACT = False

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

if ImageRedactorEngine is not None:
    engine = ImageRedactorEngine()


def _is_capturable(hwnd: int) -> bool:
    """Mirrors OBS's window filter logic."""
    if not win32gui.IsWindowVisible(hwnd):
        return False

    # Must have a non-empty title
    title = win32gui.GetWindowText(hwnd).strip()
    if not title:
        return False

    if any(title.startswith(p) for p in _EXCLUDED_TITLE_PREFIXES):
        return False

    class_name = win32gui.GetClassName(hwnd)
    if class_name in _EXCLUDED_CLASSES:
        return False

    # Must be a top-level window (no owner) — rules out tooltips, dropdowns, etc.
    if win32gui.GetWindow(hwnd, win32con.GW_OWNER):
        return False

    # Must have WS_EX_APPWINDOW or lack WS_EX_TOOLWINDOW to appear in the taskbar
    ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
    is_tool = ex_style & win32con.WS_EX_TOOLWINDOW
    is_app = ex_style & win32con.WS_EX_APPWINDOW
    if is_tool and not is_app:
        return False

    # Must have non-zero area
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    return not (right - left <= 0 or bottom - top <= 0)


def _capture_frame(window_name: str) -> Image.Image | None:
    """Grab one frame, or None if the window doesn't deliver one in time."""
    capture = WindowsCapture(
        window_name=window_name,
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
    return img


def _print_window(hwnd: int) -> Image.Image | None:
    """Ask the window to draw itself. Doesn't work for minimized windows, which
    only draw a small title bar."""
    # PrintWindow waits for the window to respond, so a frozen app would block us
    if ctypes.windll.user32.IsHungAppWindow(hwnd):
        return None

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
            return None
        pixels = bitmap.GetBitmapBits(True)
        return Image.frombuffer("RGB", (width, height), pixels, "raw", "BGRX", 0, 1)
    finally:
        memory_dc.DeleteDC()
        source_dc.DeleteDC()
        win32gui.ReleaseDC(hwnd, window_dc)
        if bitmap.GetHandle():
            win32gui.DeleteObject(bitmap.GetHandle())


def _capture_thumbnail(
    hwnd: int, window_name: str, size: tuple[int, int]
) -> str | None:
    # Windows doesn't draw minimized windows, so there is nothing to capture
    if win32gui.IsIconic(hwnd):
        return None

    # One window failing shouldn't lose the whole list
    img = None
    for grab in (lambda: _capture_frame(window_name), lambda: _print_window(hwnd)):
        try:
            img = grab()
        except Exception as e:
            print(f"Thumbnail capture failed: {e}", file=sys.stderr)
        if img:
            break

    if img is None:
        return None

    # Honestly this flag this is a bit dodgy but eh
    # something as useless as this shouldn't take itself too seriously
    # when it comes to flags and stuff
    if REDACT:
        img = _redact_pii(img)
    return _thumbnail_from_image(img, size)


def _redact_pii(img: Image.Image):
    return engine.redact(img, (10, 10, 10))


def _thumbnail_from_image(img: Image.Image, thumb_size: tuple[int, int]):
    img.thumbnail(size=thumb_size, resample=Image.Resampling.LANCZOS)
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=70, optimize=True)
    # convert to base64 string to put it in JSON
    return base64.b64encode(buf.getvalue()).decode()


def get_visible_windows(thumb_width: int = 640, thumb_height: int = 360) -> list[dict]:
    """
    Return capturable windows with metadata and a base64 JPEG thumbnail each.

    Each entry:
        {
            "hwnd":       int,
            "title":      str,
            "class_name": str,
            "pid":        int,
            "thumbnail":  str | None,   # base64 JPEG, None if window couldn't be captured
        }
    """
    results = []

    def _enum(hwnd, _):
        if not _is_capturable(hwnd):
            return

        title = win32gui.GetWindowText(hwnd).strip()
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        thumbnail = _capture_thumbnail(hwnd, title, (thumb_width, thumb_height))

        results.append(
            {
                "hwnd": hwnd,
                "title": title,
                "pid": pid,
                "thumbnail": thumbnail,
            }
        )

    win32gui.EnumWindows(_enum, None)
    return results


# there's a weird WinRT initialization error with calling windows-capture from
# aiohttp context. https://learn.microsoft.com/en-us/windows/win32/api/roapi/nf-roapi-roinitialize
# I don't think the fix is easily possible so instead I am giving windows-capture its own process.
if __name__ == "__main__":
    thumb_w = int(sys.argv[1]) if len(sys.argv) > 1 else 640
    thumb_h = int(sys.argv[2]) if len(sys.argv) > 2 else 360

    result = get_visible_windows(thumb_w, thumb_h)
    json.dump(result, sys.stdout)
