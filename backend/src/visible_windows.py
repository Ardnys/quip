import base64
import logging
from io import BytesIO

from PIL import Image

from src.platforms.base import WindowSystem

logger = logging.getLogger(__name__)

# optional redaction dependency
try:
    from presidio_image_redactor import ImageRedactorEngine

    REDACT = True
except ImportError:
    ImageRedactorEngine = None
    REDACT = False

if ImageRedactorEngine is not None:
    engine = ImageRedactorEngine()


def _capture_thumbnail(
    system: WindowSystem, window_id: int, size: tuple[int, int]
) -> str | None:
    # One window failing shouldn't lose the whole list. This also covers redaction:
    # if it fails there is no thumbnail, rather than an unredacted one.
    try:
        img = system.grab(window_id)
        if img is None:
            return None

        # Honestly this flag this is a bit dodgy but eh
        # something as useless as this shouldn't take itself too seriously
        # when it comes to flags and stuff
        if REDACT:
            img = _redact_pii(img)
        return _thumbnail_from_image(img, size)
    except Exception:
        logger.exception("Thumbnail failed for window %s", window_id)
        return None


def _redact_pii(img: Image.Image):
    return engine.redact(img, (10, 10, 10))


def _thumbnail_from_image(img: Image.Image, thumb_size: tuple[int, int]):
    img.thumbnail(size=thumb_size, resample=Image.Resampling.LANCZOS)
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=70, optimize=True)
    # convert to base64 string to put it in JSON
    return base64.b64encode(buf.getvalue()).decode()


def get_visible_windows(
    system: WindowSystem, thumb_width: int = 640, thumb_height: int = 360
) -> list[dict]:
    """
    Return capturable windows with a base64 JPEG thumbnail each.

    This takes around a second, so call it with asyncio.to_thread from the server.

    Each entry:
        {
            "hwnd":       int,          # Window.id, on every platform
            "title":      str,
            "thumbnail":  str | None,   # base64 JPEG, None if window couldn't be captured
        }
    """
    return [
        {
            "hwnd": window.id,
            "title": window.title,
            "thumbnail": _capture_thumbnail(
                system, window.id, (thumb_width, thumb_height)
            ),
        }
        for window in system.list_windows()
    ]
