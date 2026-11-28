import base64
import io
import math
import struct
import wave

import httpx
import pytest
from fastapi.testclient import TestClient

from app import egress, main, transcribe
from bankstub import BankNet


def make_wav(seconds=1.0, rate=22050, channels=1):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = b"".join(
            struct.pack("<h", int(8000 * math.sin(i / 20))) * channels
            for i in range(int(seconds * rate))
        )
        w.writeframes(frames)
    return buf.getvalue()


class Gateway(BankNet):
    def __init__(self, status=200, content="hello world"):
        super().__init__()
        self.status = status
        self.content = content
        self.payloads = []

    async def __call__(self, method, url, timeout=60, **kw):
        if "chat/completions" in url:
            egress.check(url)
            self.payloads.append(kw["json"])
            req = httpx.Request(method, url)
            if self.status >= 400:
                return httpx.Response(self.status, text="nope", request=req)
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": f" {self.content} "}}]},
                request=req,
            )
        return await super().__call__(method, url, timeout, **kw)


@pytest.fixture
def client():
    return TestClient(main.app)


def post(client, data, name="a.wav"):
    return client.post(
        "/api/transcribe", files={"file": (name, data, "application/octet-stream")},
        headers={"Authorization": "Bearer t"},
    )


def test_wav_is_converted_and_sent(client, monkeypatch):
    gw = Gateway()
    monkeypatch.setattr(egress, "request", gw)
    r = post(client, make_wav(rate=22050, channels=2))
    assert r.status_code == 200
    assert r.json() == {"text": "hello world", "model": "apertus-v1-5-8b"}
    part = gw.payloads[0]["messages"][0]["content"][1]
    assert part["type"] == "input_audio" and part["input_audio"]["format"] == "wav"
    with wave.open(io.BytesIO(base64.b64decode(part["input_audio"]["data"]))) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
        assert abs(w.getnframes() - 16000) < 5


def test_too_large(client, monkeypatch):
    monkeypatch.setattr(egress, "request", Gateway())
    assert post(client, b"RIFF" + b"\0" * (transcribe.MAX_BYTES + 1)).status_code == 413


def test_too_long(client, monkeypatch):
    monkeypatch.setattr(egress, "request", Gateway())
    assert post(client, make_wav(seconds=61, rate=8000)).status_code == 413


def test_bad_format(client, monkeypatch):
    monkeypatch.setattr(egress, "request", Gateway())
    assert post(client, b"not audio at all").status_code == 422
    assert post(client, b"RIFF1234WAVEgarbage").status_code == 422


def test_corrupt_webm(client, monkeypatch):
    monkeypatch.setattr(egress, "request", Gateway())
    assert post(client, b"\x1a\x45\xdf\xa3" + b"\0" * 50, "a.webm").status_code in (
        422,
        501,
    )


def test_gateway_rejects_audio(client, monkeypatch):
    monkeypatch.setattr(egress, "request", Gateway(status=400))
    r = post(client, make_wav())
    assert r.status_code == 502 and "rejected" in r.json()["detail"]
