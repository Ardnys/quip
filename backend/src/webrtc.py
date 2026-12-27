import asyncio
import json
import logging
import sys
from pathlib import Path

import sounddevice as sd
from aiohttp import web
from aiortc import (
    RTCConfiguration,
    RTCIceServer,
    RTCPeerConnection,
    RTCSessionDescription,
)
from aiortc.rtcrtpsender import RTCRtpSender

from src.capture import ScreenCaptureManager

logger = logging.getLogger(__name__)


STUN_SERVER = "stun:stun.l.google.com:19302"
AUDIO_SAMPLE_RATE = 48000

VISIBLE_WINDOWS_SCRIPT = Path(__file__).parent / "visible_windows.py"

pcs = set()


def find_codecs(kind, name):
    """Return the capabilities to negotiate for a codec name, ignoring case.

    Raises ValueError if aiortc doesn't support it. Passing an empty list to
    setCodecPreferences would silently allow every codec instead.
    """
    codecs = RTCRtpSender.getCapabilities(kind).codecs
    wanted = f"{kind}/{name}".lower()
    matches = [codec for codec in codecs if codec.mimeType.lower() == wanted]
    if not matches:
        raise ValueError(f"Unsupported {kind} codec: {name}")

    # Keep RTX, which resends lost packets
    rtx = [codec for codec in codecs if codec.mimeType.lower() == f"{kind}/rtx"]
    return matches + rtx


def force_codec(pc, sender, codecs):
    transceiver = next(t for t in pc.getTransceivers() if t.sender == sender)
    transceiver.setCodecPreferences(codecs)


"""
{
    sdp: pc.localDescription.sdp,
    type: pc.localDescription.type,
    // window identity — backend WILL EVENTUALLY hwnd; but for now title
    hwnd: payload.hwnd,
    windowTitle: payload.windowTitle,
    audioDevice: payload.audioDevice,
    videoCodec: payload.videoCodec,
    audioCodec: payload.audioCodec,
    captureCursor: payload.captureCursor,
    drawBorder: payload.drawBorder,
    randomlyFart: payload.randomlyFart,
    useStun: payload.useStun,
}
"""


# TODO: pydantic probs?
async def offer(request):
    params = await request.json()
    print(params)

    try:
        video_codecs = find_codecs("video", params["videoCodec"])
        audio_codecs = find_codecs("audio", params["audioCodec"])
    except ValueError as e:
        return web.Response(status=400, text=str(e))

    # Devices differ in how many channels they have, and refuse to open with more
    audio_device = params["audioDevice"]
    try:
        audio_channels = sd.query_devices(audio_device)["max_input_channels"]
        sd.check_input_settings(
            device=audio_device,
            channels=audio_channels,
            dtype="int16",
            samplerate=AUDIO_SAMPLE_RATE,
        )
    except (ValueError, sd.PortAudioError) as e:
        return web.Response(status=400, text=f"Can't use this audio device: {e}")

    offer = RTCSessionDescription(sdp=params["sdp"], type=params["type"])

    # An empty list means no STUN; leaving it out would use aiortc's default server
    ice_servers = [RTCIceServer(urls=STUN_SERVER)] if params.get("useStun") else []
    pc = RTCPeerConnection(configuration=RTCConfiguration(iceServers=ice_servers))
    pcs.add(pc)

    @pc.on("connectionstatechange")
    async def on_connectionstatechange():
        print(f"Connection state is {pc.connectionState}")
        # TODO: also handle closed i think
        if pc.connectionState in ("failed", "closed"):
            await pc.close()
            pcs.discard(pc)

    # init window capture
    _hwnd = params["hwnd"]  # TODO: use this when windows_capture is updated
    window_title = params["windowTitle"]
    cursor_capture = params["captureCursor"]  # lol
    draw_border = params["drawBorder"]

    capture_manager = ScreenCaptureManager(
        window_name=window_title,
        audio_device=audio_device,
        cursor_capture=cursor_capture,
        draw_border=draw_border,
        audio_channels=audio_channels,
        audio_samplerate=AUDIO_SAMPLE_RATE,
    )
    video = capture_manager.video
    audio = capture_manager.audio

    if video:
        video_sender = pc.addTrack(video)
        force_codec(pc, video_sender, video_codecs)

    if audio:
        audio_sender = pc.addTrack(audio)
        force_codec(pc, audio_sender, audio_codecs)

    await pc.setRemoteDescription(offer)

    answer = await pc.createAnswer()
    await pc.setLocalDescription(answer)

    return web.Response(
        content_type="application/json",
        text=json.dumps(
            {"sdp": pc.localDescription.sdp, "type": pc.localDescription.type}
        ),
    )


async def visible_windows(request):
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        str(VISIBLE_WINDOWS_SCRIPT),
        "640",
        "360",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()

    if proc.returncode != 0:
        logger.error("visible_windows subprocess failed: %s", stderr.decode())
        return web.Response(status=500, text="Failed to enumerate windows")

    return web.Response(
        content_type="application/json",
        body=b'{"windows":' + stdout + b"}",
    )


async def get_audio_devices(request):
    # Outputs can't be recorded, so only list inputs
    devices = [d for d in sd.query_devices() if d["max_input_channels"] > 0]
    return web.json_response(devices)


async def on_shutdown(app):
    coros = [pc.close() for pc in pcs]
    await asyncio.gather(*coros)
    pcs.clear()
