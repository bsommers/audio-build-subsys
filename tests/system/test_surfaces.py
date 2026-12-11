"""S1-S4, S6-S8: the CLI and MCP server over the offline `fake` provider."""

import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from types import MappingProxyType

import jsonschema
import pytest
from mcp import Client, StdioServerParameters, stdio_client

from audio_build import api
from audio_build.cli import main
from audio_build.config import AppConfig
from audio_build.core.budget import Budget
from audio_build.core.usage import UsageLedger
from audio_build.mcp_server import build_server
from audio_build.providers.base import RunContext
from audio_build.providers.fake import FakeProvider
from audio_build.providers.registry import ProviderRegistry
from audio_build.secrets import SecretSource

SCHEMAS = Path(__file__).parents[2] / "schemas"
RESULT = json.loads((SCHEMAS / "audio-result.v1.json").read_text())
ERROR = json.loads((SCHEMAS / "error.v1.json").read_text())
TOOLS = {
    "generate_audio",
    "process_audio",
    "probe_audio",
    "list_audio_providers",
    "audio_usage",
    "plan_audio_build",
    "run_audio_build",
    "draft_music_prompt",
    "review_audio",
}
SECRET = "sk-test-do-not-leak-123456"


def session(tmp_path, provider=None, env=None):
    registry = ProviderRegistry()
    instance = provider or FakeProvider()
    registry.register("fake", lambda: instance, source="test")
    return api.Session(
        root=tmp_path / "out",
        registry=registry,
        config=AppConfig(providers=MappingProxyType({})),
        ctx=RunContext(
            secrets=SecretSource(env=env or {}, credentials_path=tmp_path / "none.toml"),
            budget=Budget(max_calls=50),
            clock=lambda: 0.0,
            sleep=lambda s: None,
            log=logging.getLogger("test"),
        ),
        ledger=UsageLedger(tmp_path / "usage.jsonl"),
    )


@pytest.fixture
def cli(tmp_path, capsys):
    (tmp_path / "out").mkdir()
    default = session(tmp_path)

    def run(*args, using=None):
        code = main([*args, "--json"], session=using or default)
        return code, json.loads(capsys.readouterr().out)

    return run


def server_params(tmp_path):
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(tmp_path / "home"),  # no config and no credentials
        "AUDIO_BUILD_OUTPUT_ROOT": str(tmp_path / "out"),
    }
    return StdioServerParameters(
        command=sys.executable, args=["-m", "audio_build.mcp_server"], env=env
    )


async def test_s1_s2_s3_over_stdio_without_credentials(tmp_path):
    async with Client(stdio_client(server_params(tmp_path))) as client:
        tools = (await client.list_tools()).tools
        assert {tool.name for tool in tools} == TOOLS
        assert all(tool.description for tool in tools)

        made = await client.call_tool(
            "generate_audio", {"kind": "sfx", "prompt": "blip", "provider": "fake"}
        )
        assert not made.is_error
        (result,) = made.structured_content["results"]
        jsonschema.validate(result, RESULT)
        assert Path(result["path"]).parent == tmp_path / "out"
        assert Path(result["sidecar"]).is_file()

        # Nothing serves this kind yet; the failure is a result, not a dead server.
        failed = await client.call_tool("generate_audio", {"kind": "song", "prompt": "x"})
        assert failed.is_error
        jsonschema.validate(failed.structured_content, ERROR)
        assert not (await client.call_tool("list_audio_providers", {})).is_error


async def test_s3_missing_credential(tmp_path):
    s = session(tmp_path, FakeProvider(secret_name="FAKE_KEY"))
    async with Client(build_server(lambda: s)) as client:
        reply = await client.call_tool(
            "generate_audio", {"kind": "sfx", "prompt": "blip", "provider": "fake"}
        )
        assert reply.is_error
        assert reply.structured_content["code"] == "missing_credential"
        assert not (await client.call_tool("audio_usage", {})).is_error


def test_s4_stdout_carries_only_protocol_frames(tmp_path):
    meta = {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "t", "version": "1"},
    }
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": meta},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "generate_audio",
                "arguments": {"kind": "sfx", "prompt": "blip", "provider": "fake"},
            },
        },
    ]
    params = server_params(tmp_path)
    process = subprocess.Popen(
        [params.command, *params.args],
        env=params.env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        process.stdin.write("".join(json.dumps(m) + "\n" for m in messages))
        process.stdin.flush()
        replies = [json.loads(process.stdout.readline()) for _ in range(2)]
        process.stdin.close()
        rest = process.stdout.read()
        process.wait(timeout=10)
    finally:
        process.kill()
    assert {reply["id"] for reply in replies} == {1, 2}
    assert all(json.loads(line)["jsonrpc"] == "2.0" for line in rest.splitlines())


async def test_mcp_inputs_are_confined_to_the_root(tmp_path):
    outside = tmp_path / "private.wav"
    outside.write_bytes(b"x")
    s = session(tmp_path)
    s.root.mkdir()
    (s.root / "link.wav").symlink_to(outside)
    calls = [
        ("probe_audio", {"path": str(outside)}),
        ("process_audio", {"path": "../private.wav"}),
        ("probe_audio", {"path": "link.wav"}),
        ("review_audio", {"path": "../private.wav", "request": "x"}),
        ("generate_audio", {"kind": "sfx", "prompt": "x", "images": [str(outside)]}),
    ]
    async with Client(build_server(lambda: s)) as client:
        for name, arguments in calls:
            reply = await client.call_tool(name, arguments)
            assert reply.structured_content["code"] == "path_escape", name


async def test_mcp_timeout_is_reported(tmp_path, monkeypatch):
    class Slow(FakeProvider):
        def generate(self, req, ctx):
            import time

            time.sleep(0.5)
            return super().generate(req, ctx)

    monkeypatch.setattr("audio_build.mcp_server.TIMEOUT_S", 0.05)
    s = session(tmp_path, Slow())
    async with Client(build_server(lambda: s)) as client:
        reply = await client.call_tool(
            "generate_audio", {"kind": "sfx", "prompt": "x", "provider": "fake"}
        )
    assert reply.structured_content["code"] == "timeout"


def test_s6_every_command(cli, tmp_path):
    code, made = cli("sfx", "soft UI click", "--provider", "fake", "--duration", "2")
    assert code == 0
    (result,) = made["results"]
    jsonschema.validate(result, RESULT)
    assert Path(result["path"]).name == "sfx_soft_ui_click.wav"

    code, gen = cli("gen", "--kind", "music", "calm", "--provider", "fake", "--out", "m/calm")
    assert code == 0
    assert Path(gen["results"][0]["path"]) == tmp_path / "out" / "m" / "calm.wav"

    code, probed = cli("probe", result["path"])
    assert (code, probed["duration_s"]) == (0, pytest.approx(2.0))
    assert probed["provenance"] == result["provenance"]

    code, done = cli("process", result["path"], "--channels", "2", "--lufs", "-20", "--loop")
    assert code == 0
    jsonschema.validate(done, RESULT)
    assert done["channels"] == 2
    assert done["provenance"]["prompt"] == "soft UI click"
    assert done["provenance"]["cost"]["basis"] == "free"
    assert done["provenance"]["post_chain"][0] == "channels:2"

    assert cli("providers")[1]["providers"][0]["id"] == "fake"
    code, doctor = cli("doctor")
    assert code == 0
    assert "no provider is ready for: ambience, music, sfx, song, speech, stinger" in (
        doctor["problems"]
    )  # this session has only `fake`, which routing never picks
    assert cli("usage", "--month", "2026-01")[1]["calls"] == 0


@pytest.mark.parametrize("sidecar", [None, "{", '{"provenance": {"provider": 3}}'])
def test_process_a_file_of_unknown_origin(cli, tmp_path, sidecar):
    code, made = cli("sfx", "x", "--provider", "fake")
    source = Path(made["results"][0]["path"])
    Path(made["results"][0]["sidecar"]).unlink()
    if sidecar:
        Path(f"{source}.audio.json").write_text(sidecar)
    code, done = cli("process", str(source), "--out", "clean")
    assert code == 0
    jsonschema.validate(done, RESULT)
    assert done["provenance"]["provider"] == "local"
    assert done["provenance"]["kind"] is None
    assert bool(done["warnings"]) == bool(sidecar)


@pytest.mark.parametrize(
    ("args", "exit_code", "code"),
    [
        (["sfx"], 2, "validation_error"),
        (["gen", "--kind", "nope", "x"], 2, "validation_error"),
        (["sfx", "x", "--provider-opt", "broken"], 2, "validation_error"),
        (["song", "x"], 2, "unsupported_capability"),
        (["sfx", "x", "--provider", "fake", "--out", "../x"], 2, "path_escape"),
        (["probe", "missing.wav"], 2, "validation_error"),
        (["usage", "--month", "soon"], 2, "validation_error"),
    ],
)
def test_s6_errors_and_exit_codes(cli, args, exit_code, code):
    got, error = cli(*args)
    assert (got, error["code"]) == (exit_code, code)
    jsonschema.validate(error, ERROR)


@pytest.mark.parametrize(
    ("outcome", "exit_code"), [("filtered", 4), (500, 5), ("empty", 5), (401, 3)]
)
def test_s6_provider_failures_never_leak_the_key(cli, tmp_path, capsys, outcome, exit_code):
    provider = FakeProvider(outcomes=[outcome] * 3, secret_name="FAKE_KEY")
    s = session(tmp_path, provider, env={"FAKE_KEY": SECRET})
    code, error = cli("sfx", "x", "--provider", "fake", using=s)
    assert code == exit_code
    assert SECRET not in json.dumps(error) + capsys.readouterr().err


def test_s6_budget_exit_code(cli, tmp_path):
    s = session(tmp_path)
    s.ctx.budget.__init__(max_calls=1)
    assert cli("sfx", "a", "--provider", "fake", using=s)[0] == 0
    assert cli("sfx", "b", "--provider", "fake", using=s)[0] == 7


async def test_s7_cli_and_mcp_return_the_same_bytes(tmp_path, capsys):
    s = session(tmp_path)
    arguments = {"kind": "sfx", "prompt": "blip", "provider": "fake", "overwrite": True}
    assert main(
        ["sfx", "blip", "--provider", "fake", "--force", "--json"], session=s
    ) == 0
    from_cli = capsys.readouterr().out
    async with Client(build_server(lambda: s)) as client:
        reply = await client.call_tool("generate_audio", arguments)
    assert reply.content[0].text + "\n" == from_cli


def test_s8_init(cli, tmp_path):
    code, made = cli("init")
    assert code == 0
    assert [Path(p).name for p in made["written"]] == ["audio.toml", "audio-build.mcp.json"]
    snippet = json.loads((tmp_path / "out" / "audio-build.mcp.json").read_text())
    assert snippet["mcpServers"]["audio-build"]["command"] == "audio-build-mcp"
    code, error = cli("init")
    assert (code, error["code"]) == (2, "file_exists")
    assert cli("init", "--force")[0] == 0


def test_library_exports():
    import audio_build

    assert audio_build.probe is api.probe
    with pytest.raises(AttributeError):
        audio_build.nope  # noqa: B018


async def test_s2_sfx_routes_to_procedural_over_stdio(tmp_path):
    async with Client(stdio_client(server_params(tmp_path))) as client:
        made = await client.call_tool("generate_audio", {"kind": "sfx", "prompt": "coin pickup"})
        (result,) = made.structured_content["results"]
        assert result["provenance"]["provider"] == "procedural"
        assert any("preset 'coin'" in warning for warning in result["warnings"])
        refused = await client.call_tool("generate_audio", {"kind": "sfx", "prompt": "dog bark"})
        assert refused.structured_content["code"] == "unsupported_capability"
        assert "coin" in refused.structured_content["hint"]


def test_draft_and_review_commands(cli, tmp_path, monkeypatch):
    from audio_build.assist import Draft, Review, Section

    seen = {}

    def fake_draft(ask, ctx, **options):
        seen["draft"] = (ask, options["kind"], options["instrumental"])
        return Draft("a theme", 90, "A minor", ("x",), (Section("0:00", "intro"),), None, "m")

    def fake_review(path, request, ctx, **options):
        seen["review"] = (path.name, request, options["loopable"])
        return Review(4, True, False, False, ("quiet",), "fine", "m")

    monkeypatch.setattr(api, "_draft", fake_draft)
    monkeypatch.setattr(api, "_review", fake_review)
    code, drafted = cli("draft", "boss fight", "--kind", "music", "--instrumental")
    assert code == 0 and drafted["bpm"] == 90
    assert seen["draft"] == ("boss fight", "music", True)

    code, made = cli("sfx", "soft UI click", "--provider", "fake", "--duration", "1")
    path = made["results"][0]["path"]
    code, reviewed = cli("review", path, "a click", "--loopable")
    assert code == 0 and reviewed["score"] == 4
    assert seen["review"] == (Path(path).name, "a click", True)
    code, missing = cli("review", str(tmp_path / "nope.wav"), "x")
    assert code != 0 and missing["code"]


def test_draft_and_review_need_a_key(cli, tmp_path):
    code, error = cli("draft", "boss fight")
    assert code != 0 and error["code"] == "missing_credential"


async def test_s5_run_audio_build_needs_confirm(tmp_path):
    fake = FakeProvider()
    s = session(tmp_path, provider=fake)
    s.root.mkdir()
    (s.root / "audio.toml").write_text(
        'schema = 1\noutput_root = "out"\n[defaults]\nprovider = "fake"\n'
        '[[asset]]\nid = "a"\nkind = "music"\nprompt = "calm"\n'
    )
    async with Client(build_server(lambda: s)) as client:
        planned = await client.call_tool("plan_audio_build", {"manifest": "audio.toml"})
        assert planned.structured_content["to_build"] == 1
        asked = await client.call_tool("run_audio_build", {"manifest": "audio.toml"})
        assert asked.structured_content["confirmed"] is False
        assert asked.structured_content["to_build"] == 1 and fake.calls == 0
        done = await client.call_tool(
            "run_audio_build", {"manifest": "audio.toml", "confirm": True}
        )
        assert done.structured_content["built"] == 1 and fake.calls == 1
        again = await client.call_tool(
            "run_audio_build", {"manifest": "audio.toml", "confirm": True}
        )
        assert again.structured_content["skipped"] == 1 and fake.calls == 1
        outside = tmp_path / "elsewhere.toml"
        outside.write_text("schema = 1\n")
        for tool in ("plan_audio_build", "run_audio_build"):
            reply = await client.call_tool(tool, {"manifest": str(outside), "confirm": True})
            assert reply.structured_content["code"] == "path_escape", tool
