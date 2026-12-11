"""`audio-build-mcp`: the stdio MCP server. Each tool is one `audio_build.api` call."""

from __future__ import annotations

import functools
import os
from collections.abc import Callable
from typing import Any, Literal

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent, ToolAnnotations

from audio_build import __version__, api
from audio_build.secrets import SecretSource

TIMEOUT_S = 300.0

Kind = Literal["song", "music", "stinger", "sfx", "ambience", "speech"]
Format = Literal["wav", "mp3", "ogg", "flac"]

_INSTRUCTIONS = (
    "Generates and processes audio files. Call list_audio_providers first: it is free and shows "
    "which kinds can be generated. Generation by an online provider costs money. All files are "
    "read and written under the server's output root, and every file written gets a "
    "<file>.audio.json provenance record."
)


def build_server(session_factory: Callable[[], api.Session]) -> MCPServer:
    """The session is created on first use, so tools list even with a broken setup."""
    server = MCPServer("audio-build", instructions=_INSTRUCTIONS, version=__version__)
    get_session = functools.lru_cache(maxsize=1)(session_factory)

    async def call(work: Callable[[api.Session], dict[str, Any]]) -> CallToolResult:
        secrets = SecretSource()
        try:
            session = get_session()
            secrets = session.ctx.secrets
            with anyio.fail_after(TIMEOUT_S):
                payload = await anyio.to_thread.run_sync(work, session, abandon_on_cancel=True)
        except TimeoutError:
            payload = {
                "code": "timeout",
                "message": f"No result after {TIMEOUT_S:g} s",
                "hint": "The call may still finish and be billed; check the output root",
                "provider": None,
            }
            return _reply(payload, is_error=True)
        except Exception as exc:  # the server stays up; the caller gets error.v1
            return _reply(api.error_json(exc, secrets), is_error=True)
        return _reply(payload)

    @server.tool(annotations=ToolAnnotations(destructive_hint=True, open_world_hint=True))
    async def generate_audio(
        kind: Kind,
        prompt: str,
        out: str | None = None,
        fmt: Format | None = None,
        provider: str | None = None,
        model: str | None = None,
        max_cost_usd: float | None = None,
        duration_s: float | None = None,
        variations: int = 1,
        lyrics: str | None = None,
        voice: str | None = None,
        script: str | None = None,
        instrumental: bool | None = None,
        bpm: int | None = None,
        key: str | None = None,
        seed: int | None = None,
        images: list[str] | None = None,
        loopable: bool = False,
        loudness_lufs: float | None = None,
        peak_dbtp: float = -1.0,
        trim_silence: bool = False,
        sample_rate: int | None = None,
        channels: int | None = None,
        overwrite: bool = False,
        provider_opts: dict[str, Any] | None = None,
    ) -> CallToolResult:
        """Generate a song, music, stinger, sound effect, ambience or speech file.

        COSTS MONEY with online providers; set max_cost_usd to cap one request. The process also
        has a call limit. `out` and `images` are relative to the output root. variations is 1-4,
        each billed. Existing files are kept unless overwrite is true. Google output carries a
        SynthID watermark. Gives up after 300 s.
        """

        def work(session: api.Session) -> dict[str, Any]:
            results = api.generate(
                session,
                kind=kind,
                prompt=prompt,
                out=out,
                fmt=fmt,
                provider=provider,
                model=model,
                max_cost_usd=max_cost_usd,
                duration_s=duration_s,
                variations=variations,
                lyrics=lyrics,
                voice=voice,
                script=script,
                instrumental=instrumental,
                bpm=bpm,
                key=key,
                seed=seed,
                images=tuple(str(api.confined(session.root, i)) for i in images or ()),
                loopable=loopable,
                loudness_lufs=loudness_lufs,
                peak_dbtp=peak_dbtp,
                trim_silence=trim_silence,
                sample_rate=sample_rate,
                channels=channels,
                overwrite=overwrite,
                provider_opts=provider_opts or {},
            )
            return {"schema": 1, "results": [result.to_json() for result in results]}

        return await call(work)

    @server.tool(annotations=ToolAnnotations(destructive_hint=True, open_world_hint=False))
    async def process_audio(
        path: str,
        out: str | None = None,
        fmt: Format | None = None,
        loudness_lufs: float | None = None,
        peak_dbtp: float = -1.0,
        trim_silence: bool = False,
        sample_rate: int | None = None,
        channels: int | None = None,
        loopable: bool = False,
        bpm: int | None = None,
        overwrite: bool = False,
    ) -> CallToolResult:
        """Process an existing audio file under the output root. Free and local.

        Normalize loudness (e.g. -16 LUFS), trim silence, make a seamless loop, resample,
        change channels or convert format. Writes a new file; the input is kept unless
        `out` names it and overwrite is true.
        """

        def work(session: api.Session) -> dict[str, Any]:
            return api.post_process(
                session,
                api.confined(session.root, path),
                out=out,
                fmt=fmt,
                loudness_lufs=loudness_lufs,
                peak_dbtp=peak_dbtp,
                trim_silence=trim_silence,
                sample_rate=sample_rate,
                channels=channels,
                loopable=loopable,
                bpm=bpm,
                overwrite=overwrite,
            ).to_json()

        return await call(work)

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def plan_audio_build(
        manifest: str, only: list[str] | None = None, force: bool = False
    ) -> CallToolResult:
        """Show what building an audio.toml manifest would make, and what it would cost. Free.

        Lists each asset as build, skip (up to date) or blocked, with the provider and an
        estimated cost. Call this before run_audio_build.
        """
        return await call(
            lambda s: api.plan(
                s, api.confined(s.root, manifest), only=only or (), force=force, confine=True
            ).to_json()
        )

    @server.tool(annotations=ToolAnnotations(destructive_hint=True, open_world_hint=True))
    async def run_audio_build(
        manifest: str,
        confirm: bool = False,
        only: list[str] | None = None,
        force: bool = False,
        max_cost_usd: float | None = None,
    ) -> CallToolResult:
        """Build an audio.toml manifest: generate only the assets that are out of date.

        This can cost money. Without `confirm=true` it only returns the plan and generates
        nothing. Show the plan and its cost to the user, then call again with confirm=true.
        Files are written under the manifest's output_root and tracked in audio.lock.json.
        """

        def work(session: api.Session) -> dict[str, Any]:
            path = api.confined(session.root, manifest)
            if not confirm:
                shown = api.plan(
                    session, path, only=only or (), force=force,
                    max_cost_usd=max_cost_usd, confine=True,
                ).to_json()  # fmt: skip
                return {**shown, "confirmed": False, "next": "Call again with confirm=true"}
            return api.build(
                session, path, only=only or (), force=force,
                max_cost_usd=max_cost_usd, confine=True,
            ).to_json()  # fmt: skip

        return await call(work)

    @server.tool(annotations=ToolAnnotations(open_world_hint=True))
    async def draft_music_prompt(
        ask: str, kind: Kind = "song", instrumental: bool | None = None
    ) -> CallToolResult:
        """Expand a short idea into a full music prompt, tempo, key, sections and lyrics.

        One small paid Gemini call. Nothing is generated: show the draft to the user, then pass
        the parts you keep to generate_audio.
        """
        return await call(
            lambda s: api.draft(s, ask, kind=kind, instrumental=instrumental).to_json()
        )

    @server.tool(annotations=ToolAnnotations(open_world_hint=True))
    async def review_audio(path: str, request: str, loopable: bool = False) -> CallToolResult:
        """Have Gemini listen to a file under the output root and judge it against `request`.

        One small paid call. The 1-5 score is an opinion, not a measurement.
        """
        return await call(
            lambda s: api.review(
                s, api.confined(s.root, path), request, loopable=loopable
            ).to_json()
        )

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def probe_audio(path: str) -> CallToolResult:
        """Measure an audio file under the output root: duration, rate, peak, clipping, origin."""
        return await call(lambda s: api.probe(api.confined(s.root, path)).to_json())

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def list_audio_providers() -> CallToolResult:
        """Providers, what each can generate, and whether it is ready. Free; call this first."""
        return await call(api.providers_json)

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def audio_usage(month: str | None = None) -> CallToolResult:
        """Recorded spend for a month (YYYY-MM, default current) against the allowance."""
        return await call(lambda s: api.usage(s, month))

    return server


def _reply(payload: dict[str, Any], *, is_error: bool = False) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=api.dumps(payload))],
        structured_content=payload,
        is_error=is_error,
    )


def main() -> None:
    root = os.environ.get("AUDIO_BUILD_OUTPUT_ROOT")
    build_server(lambda: api.Session.create(root)).run("stdio")


if __name__ == "__main__":  # pragma: no cover
    main()
