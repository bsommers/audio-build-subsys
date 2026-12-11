"""LV1-LV3: real Lyria calls. Costs about $0.16. Run with AUDIO_BUILD_LIVE=1."""

import os

import pytest

from audio_build.core.generate import generate
from audio_build.core.usage import UsageLedger
from audio_build.models import AudioRequest, AudioSpec, OutputSpec

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("AUDIO_BUILD_LIVE") != "1", reason="costs credits"),
]


@pytest.mark.parametrize(
    ("kind", "fmt", "model", "image"),
    [
        ("music", "mp3", "lyria-3-clip-preview", False),  # LV1
        ("music", "wav", "lyria-3.5", False),  # LV2
        ("stinger", "wav", None, True),  # LV3 (image input) plus the stinger cut
    ],
    ids=["lv1", "lv2", "lv3"],
)
def test_lyria(tmp_path, kind, fmt, model, image):
    images = ()
    if image:
        import struct
        import zlib

        def chunk(tag, data):
            body = tag + data
            return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

        rows = b"".join(b"\0" + bytes((y * 4, 80, 160)) * 64 for y in range(64))
        path = tmp_path / "sky.png"
        path.write_bytes(
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows))
            + chunk(b"IEND", b"")
        )
        images = (str(path),)
    request = AudioRequest(
        spec=AudioSpec(
            kind=kind,
            prompt="An original gentle marimba and soft synth motif for a puzzle game.",
            images=images,
        ),
        out=OutputSpec("out", fmt=fmt),
        model=model,
        max_cost_usd=0.10,
    )
    [result] = generate(request, root=tmp_path, ledger=UsageLedger(tmp_path / "usage.json"))
    assert result.provenance.provider == "lyria" and result.fmt == fmt
    assert result.duration_s == pytest.approx(5, abs=0.5) if kind == "stinger" else (
        result.duration_s > 20
    )
