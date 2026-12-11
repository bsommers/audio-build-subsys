"""A fake Gemini network for the real SDK: records requests, plays back replies."""

import base64
import io
import json
import wave

import httpx2


def wav(seconds=0.25, rate=24000):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"\x00\x20\x00\xe0" * int(rate * seconds / 2))
    return buffer.getvalue()


def audio_reply(data=None, mime="audio/wav"):
    part = {"type": "audio", "mime_type": mime, "data": base64.b64encode(data or wav()).decode()}
    return 200, _interaction(part)


def text_reply(text):
    return 200, _interaction({"type": "text", "text": text})


def json_reply(value):
    return text_reply(json.dumps(value))


def error_reply(status, code="x", message="failed"):
    return status, {"error": {"code": code, "message": message}}


def _interaction(part):
    return {
        "id": "",
        "status": "completed",
        "object": "interaction",
        "model": "m",
        "created": "2026-12-10T00:00:00Z",
        "updated": "2026-12-10T00:00:00Z",
        "steps": [{"type": "model_output", "content": [part]}],
    }


class Network:
    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []

    @property
    def transport(self):
        return httpx2.MockTransport(self._handle)

    def _handle(self, request):
        self.sent.append(json.loads(request.content))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return httpx2.Response(reply[0], json=reply[1])
