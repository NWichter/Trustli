
import array
import base64
import io
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import httpx

from . import egress, settings

MAX_BYTES = 10 * 1024 * 1024
MAX_SECONDS = 60
TARGET_RATE = 16000
INSTRUCTION = (
    "Transcribe exactly, keep the language (German/English), output only the transcript"
)


class TranscribeError(Exception):
    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


def _resample(samples: array.array, src: int, dst: int) -> array.array:
    if src == dst or not samples:
        return samples
    n = max(1, int(len(samples) * dst / src))
    step = src / dst
    out = array.array("h")
    last = len(samples) - 1
    for i in range(n):
        pos = i * step
        j = int(pos)
        frac = pos - j
        a = samples[min(j, last)]
        b = samples[min(j + 1, last)]
        out.append(int(a + (b - a) * frac))
    return out


def _pcm16_mono(raw: bytes, channels: int) -> array.array:
    samples = array.array("h")
    samples.frombytes(raw[: len(raw) - len(raw) % 2])
    if sys.byteorder == "big":
        samples.byteswap()
    if channels > 1:
        samples = array.array(
            "h",
            (
                sum(samples[i : i + channels]) // channels
                for i in range(0, len(samples) - channels + 1, channels)
            ),
        )
    return samples


def _wav_bytes(samples: array.array) -> bytes:
    if sys.byteorder == "big":
        samples.byteswap()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TARGET_RATE)
        w.writeframes(samples.tobytes())
    return buf.getvalue()


def _from_wav(data: bytes) -> bytes:
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            channels, width, rate, frames = (
                w.getnchannels(),
                w.getsampwidth(),
                w.getframerate(),
                w.getnframes(),
            )
            if rate <= 0 or frames / rate > MAX_SECONDS:
                raise TranscribeError(
                    f"Audio is longer than {MAX_SECONDS} seconds", 413
                )
            if width != 2:
                raise TranscribeError("Only 16-bit WAV is supported", 422)
            raw = w.readframes(frames)
    except (wave.Error, EOFError) as exc:
        raise TranscribeError("Not a readable WAV file", 422) from exc
    return _wav_bytes(_resample(_pcm16_mono(raw, channels), rate, TARGET_RATE))


def _from_webm(data: bytes) -> bytes:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise TranscribeError("WebM decoding is not available on this server", 501)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "in.webm"
        src.write_bytes(data)
        try:
            proc = subprocess.run(
                [
                    ffmpeg,
                    "-v",
                    "error",
                    "-nostdin",
                    "-i",
                    str(src),
                    "-t",
                    str(MAX_SECONDS + 1),
                    "-ac",
                    "1",
                    "-ar",
                    str(TARGET_RATE),
                    "-f",
                    "wav",
                    "-",
                ],
                capture_output=True,
                timeout=30,
            )
        except subprocess.TimeoutExpired as exc:
            raise TranscribeError("Audio conversion timed out", 422) from exc
    if proc.returncode != 0 or not proc.stdout:
        raise TranscribeError("Not a readable WebM file", 422)
    # ffmpeg writes a streaming header with unknown length, so rewrap through wave
    raw = proc.stdout[44:]
    if len(raw) / 2 / TARGET_RATE > MAX_SECONDS:
        raise TranscribeError(f"Audio is longer than {MAX_SECONDS} seconds", 413)
    samples = array.array("h")
    samples.frombytes(raw[: len(raw) - len(raw) % 2])
    return _wav_bytes(samples)


def to_wav16k(data: bytes) -> bytes:
    if len(data) > MAX_BYTES:
        raise TranscribeError("Audio is larger than 10 MB", 413)
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return _from_wav(data)
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return _from_webm(data)
    raise TranscribeError("Unsupported audio format, send WAV or WebM", 422)


async def transcribe(data: bytes) -> dict:
    wav = to_wav16k(data)
    payload = {
        "model": settings.llm_model(),
        "temperature": 0,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": INSTRUCTION},
                    {
                        "type": "input_audio",
                        "input_audio": {
                            "data": base64.b64encode(wav).decode(),
                            "format": "wav",
                        },
                    },
                ],
            }
        ],
    }
    try:
        resp = await egress.request(
            "POST",
            f"{settings.llm_url()}/chat/completions",
            timeout=90,
            json=payload,
            headers={"Authorization": f"Bearer {settings.llm_key()}"},
        )
    except (httpx.HTTPError, egress.EgressBlocked) as exc:
        raise TranscribeError(
            f"Apertus endpoint unreachable: {type(exc).__name__}", 502
        ) from exc
    if resp.status_code >= 400:
        raise TranscribeError(
            f"The Apertus gateway rejected the audio input (HTTP {resp.status_code})",
            502,
        )
    try:
        text = resp.json()["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise TranscribeError(
            "Apertus endpoint returned an unexpected response", 502
        ) from exc
    return {"text": (text or "").strip(), "model": settings.llm_model()}
