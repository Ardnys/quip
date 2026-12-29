# quip — backend

Python/aiohttp backend for quip. Captures a target application window and its audio, then streams both to the browser over WebRTC.

**Windows only.** Relies on the Windows Graphics Capture API via [windows-capture](https://github.com/NiiightmareXD/windows-capture) for both window thumbnails and the live stream, and [sounddevice](https://python-sounddevice.readthedocs.io) for audio input.

## Modules

- **`src/capture.py`** — `ScreenCaptureManager`: manages the video capture thread, audio input stream, and feeds encoded frames into the aiortc pipeline.
- **`src/webrtc.py`** — aiohttp route handlers for `/api/offer`, `/api/windows`, `/api/audio_devices`, and static file serving.
- **`src/platforms/`** — the code that differs per operating system: listing windows, checking them and taking a picture of one. `get_window_system()` picks the platform; only Windows is supported so far.
- **`src/visible_windows.py`** — builds the window list with a thumbnail for each, using the platform code. The server runs it in a worker thread (`asyncio.to_thread`) so it doesn't block the event loop.

## Development

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run main.py
```

### Optional thumbnail redaction

```bash
uv run --extra redaction main.py
```

The frontend dev server (Vite) must also be running separately. See the [frontend README](https://github.com/Ardnys/quip/blob/main/frontend/README.md).

## Contributing

Contributions are welcome. Please create an issue first.
