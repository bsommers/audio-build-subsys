"""The library surface. The CLI and MCP server only translate to and from these calls."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, cast, get_args

from audio_build import __version__
from audio_build.assist import Draft, Review
from audio_build.assist import draft as _draft
from audio_build.assist import review as _review
from audio_build.config import AppConfig, load_config
from audio_build.core import build as _build
from audio_build.core.audio import AudioInfo, probe_audio
from audio_build.core.build import BuildPlan, BuildReport
from audio_build.core.generate import generate as _generate
from audio_build.core.generate import save, shared_budget
from audio_build.core.paths import OutputRoot, sidecar_path
from audio_build.core.post import finish
from audio_build.core.router import provider_infos
from audio_build.core.usage import UsageLedger
from audio_build.errors import (
    AudioBuildError,
    FileExists,
    PathEscape,
    PostProcessError,
    ValidationError,
)
from audio_build.errors import error_json as _error_json
from audio_build.models import (
    VALID_FORMATS,
    VALID_KINDS,
    AudioFormat,
    AudioRequest,
    AudioResult,
    AudioSpec,
    CostBasis,
    CostEstimate,
    OutputSpec,
    Provenance,
    ProviderInfo,
)
from audio_build.providers.base import RunContext
from audio_build.providers.registry import ProviderRegistry, default_registry
from audio_build.secrets import SecretSource

_MAX_INPUT_BYTES = 500 * 1024 * 1024
_MAX_SIDECAR_BYTES = 1024 * 1024


@dataclass(frozen=True)
class Session:
    """Everything a call depends on; surfaces and tests build one and pass it in."""

    root: Path
    registry: ProviderRegistry
    config: AppConfig
    ctx: RunContext
    ledger: UsageLedger = field(default_factory=UsageLedger)

    @classmethod
    def create(cls, root: Path | str | None = None) -> Session:
        return cls(
            root=Path(root or Path.cwd()).expanduser().resolve(),
            registry=default_registry(),
            config=load_config(),
            ctx=RunContext(secrets=SecretSource()),
        )


@dataclass(frozen=True)
class ProbeResult:
    """A file as measured, with its recorded origin if it has a sidecar."""

    path: Path
    info: AudioInfo
    provenance: Provenance | None
    warnings: tuple[str, ...] = ()

    def to_json(self) -> dict[str, Any]:
        info = self.info
        return {
            "schema": 1,
            "path": str(self.path),
            "fmt": info.fmt,
            "duration_s": info.duration_s,
            "sample_rate": info.sample_rate,
            "channels": info.channels,
            "peak_dbfs": info.peak_dbfs,
            "clipped": info.clipped,
            "provenance": None if self.provenance is None else self.provenance.to_json(),
            "warnings": list(self.warnings),
        }


def dumps(payload: Mapping[str, Any]) -> str:
    """The one JSON encoding every surface emits."""
    return json.dumps(payload, sort_keys=True, indent=2)


def error_json(exc: Exception, secrets: SecretSource) -> dict[str, Any]:
    """Any failure as an error.v1 object with secrets removed."""
    return _error_json(exc, secrets.redact)


def confined(root: Path, path: str) -> Path:
    """An input path an agent may read: inside `root`, symlinks resolved."""
    real = Path(os.path.realpath(root / path))
    if not real.is_relative_to(Path(os.path.realpath(root))):
        raise PathEscape(f"Input path {path!r} is outside the output root {root}")
    return real


def generate(
    session: Session,
    *,
    kind: str,
    prompt: str,
    out: str | None = None,
    fmt: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    max_cost_usd: float | None = None,
    loudness_lufs: float | None = None,
    peak_dbtp: float = -1.0,
    trim_silence: bool = False,
    sample_rate: int | None = None,
    channels: int | None = None,
    overwrite: bool = False,
    **spec: Any,
) -> list[AudioResult]:
    """Generate audio from flat arguments; `spec` takes the other AudioSpec fields."""
    request = AudioRequest(
        spec=AudioSpec(kind=kind, prompt=prompt, **spec),  # type: ignore[arg-type]
        out=OutputSpec(
            path=out or _default_name(kind, prompt),
            fmt=_format(fmt, out, "wav"),
            sample_rate=sample_rate,
            channels=channels,  # type: ignore[arg-type]
            loudness_lufs=loudness_lufs,
            peak_dbtp=peak_dbtp,
            trim_silence=trim_silence,
            overwrite=overwrite,
        ),
        provider=provider,
        model=model,
        max_cost_usd=max_cost_usd,
    )
    return _generate(
        request,
        registry=session.registry,
        root=session.root,
        ctx=session.ctx,
        config=session.config,
        ledger=session.ledger,
    )


def plan(
    session: Session,
    manifest: Path | str,
    *,
    only: Sequence[str] = (),
    force: bool = False,
    max_cost_usd: float | None = None,
    confine: bool = False,
) -> BuildPlan:
    """What a build would make and cost. Free. `confine` keeps it inside the session root."""
    return _build.plan(
        manifest,
        registry=session.registry,
        config=session.config,
        ctx=session.ctx,
        only=only,
        force=force,
        max_cost_usd=max_cost_usd,
        confine_to=session.root if confine else None,
    )


def build(
    session: Session,
    manifest: Path | str,
    *,
    only: Sequence[str] = (),
    force: bool = False,
    jobs: int = 2,
    max_cost_usd: float | None = None,
    confine: bool = False,
) -> BuildReport:
    """Generate only what is out of date, then record it in the manifest's lock file."""
    return _build.build(
        manifest,
        registry=session.registry,
        config=session.config,
        ctx=session.ctx,
        ledger=session.ledger,
        only=only,
        force=force,
        jobs=jobs,
        max_cost_usd=max_cost_usd,
        confine_to=session.root if confine else None,
    )


def draft(
    session: Session,
    ask: str,
    *,
    kind: str = "song",
    instrumental: bool | None = None,
    transport: Any = None,
) -> Draft:
    """Expand a short ask into a Lyria prompt. One paid call; nothing is generated."""
    return _draft(
        ask,
        _assist_ctx(session),
        kind=kind,
        instrumental=instrumental,
        ledger=session.ledger,
        transport=transport,
    )


def review(
    session: Session,
    path: Path | str,
    request: str,
    *,
    loopable: bool = False,
    transport: Any = None,
) -> Review:
    """Have Gemini listen to a file and score it against the request. One paid call."""
    return _review(
        _input_file(path),
        request,
        _assist_ctx(session),
        loopable=loopable,
        ledger=session.ledger,
        transport=transport,
    )


def _assist_ctx(session: Session) -> RunContext:
    """The paid helpers count against the same per-process call budget as generation."""
    budget = session.ctx.budget or shared_budget(session.config)
    return replace(session.ctx, budget=budget)


def probe(path: Path | str) -> ProbeResult:
    source = _input_file(path)
    provenance, warnings = _read_sidecar(source)
    return ProbeResult(source, probe_audio(source), provenance, warnings)


def post_process(
    session: Session,
    path: Path | str,
    *,
    out: str | None = None,
    fmt: str | None = None,
    loudness_lufs: float | None = None,
    peak_dbtp: float = -1.0,
    trim_silence: bool = False,
    sample_rate: int | None = None,
    channels: int | None = None,
    loopable: bool = False,
    bpm: int | None = None,
    overwrite: bool = False,
) -> AudioResult:
    """Process an existing file into the output root, keeping its recorded origin."""
    source = _input_file(path)
    source_fmt = cast(AudioFormat, source.suffix.lstrip(".").lower())
    if bpm is not None and not 40 <= bpm <= 240:
        raise ValidationError(f"bpm must be between 40 and 240, got {bpm}")
    output = OutputSpec(
        path=out or f"{source.stem}_processed",
        fmt=_format(fmt, out, source_fmt),
        sample_rate=sample_rate,
        channels=channels,  # type: ignore[arg-type]
        loudness_lufs=loudness_lufs,
        peak_dbtp=peak_dbtp,
        trim_silence=trim_silence,
        overwrite=overwrite,
    )
    target = OutputRoot(session.root).resolve(output.path, output.fmt, overwrite=overwrite)
    if not overwrite and os.path.lexists(sidecar_path(target)):
        raise FileExists(f"Output already exists: {sidecar_path(target)}")

    origin, warnings = _read_sidecar(source)
    data = source.read_bytes()
    done = finish(data, source_fmt, output, loopable=loopable, bpm=bpm)
    settings = [asdict(output) | {"path": None, "overwrite": None}, loopable, bpm]
    digest = hashlib.sha256(data + json.dumps(settings, sort_keys=True).encode()).hexdigest()
    result = AudioResult(
        path=target,
        fmt=done.info.fmt,
        duration_s=done.info.duration_s,
        sample_rate=done.info.sample_rate,
        channels=done.info.channels,
        peak_dbfs=done.info.peak_dbfs,
        loudness_lufs=done.loudness_lufs,
        clipped=done.info.clipped,
        provenance=Provenance(
            provider=origin.provider if origin else "local",
            model=origin.model if origin else "post-process",
            kind=origin.kind if origin else None,
            prompt=origin.prompt if origin else None,
            lyrics=origin.lyrics if origin else None,
            seed=origin.seed if origin else None,
            request_sha256=digest,
            created_at=datetime.fromtimestamp(session.ctx.clock(), tz=timezone.utc).isoformat(),
            cost=CostEstimate(usd=0.0, credits=None, basis="free"),
            watermark=origin.watermark if origin else None,
            license_ref=origin.license_ref if origin else "unknown",
            tool_version=__version__,
            post_chain=(*(origin.post_chain if origin else ()), *done.chain),
        ),
        sidecar=sidecar_path(target),
        warnings=(*warnings, *done.warnings),
    )
    save(result, done.data, overwrite=overwrite)
    return result


def providers(session: Session) -> list[ProviderInfo]:
    return provider_infos(session.registry, session.config, session.ctx)


def providers_json(session: Session) -> dict[str, Any]:
    return {"schema": 1, "providers": [_provider_json(info) for info in providers(session)]}


def usage(session: Session, month: str | None = None) -> dict[str, Any]:
    """Recorded spend for one UTC month against the configured allowance."""
    if month is not None and not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise ValidationError(f"month must look like YYYY-MM, got {month!r}")
    summary = session.ledger.month_summary(
        allowance_usd=session.config.allowances.api_credits_usd, month=month
    )
    return {"schema": 1, **asdict(summary), "warnings": list(summary.warnings)}


def doctor(session: Session) -> dict[str, Any]:
    """Local checks only: no network and no paid calls."""
    report = providers_json(session)
    report["ffmpeg"] = shutil.which("ffmpeg") is not None
    report["output_root"] = str(session.root)
    problems = []
    if not report["ffmpeg"]:
        problems.append("ffmpeg is not installed: only unresampled WAV output works")
    for info in report["providers"]:
        if info["enabled"] and not info["ok"]:
            problems.append(f"{info['id']}: {info['reason']}")
    ready = {info["id"]: info["kinds"] for info in report["providers"]
             if info["enabled"] and info["ok"]}
    uncovered = [
        kind
        for kind, candidates in sorted(session.config.routing.items())
        if candidates and not any(kind in ready.get(name, ()) for name in candidates)
    ]
    if uncovered:
        problems.append(f"no provider is ready for: {', '.join(uncovered)}")
    problems += usage(session)["warnings"]
    report["problems"] = problems
    return report


_MANIFEST = """\
# audio-build manifest. `audio-build build` is not available yet.
schema = 1
output_root = "assets/audio"
max_cost_usd = 5.00

[defaults]
fmt = "ogg"
loudness_lufs = -16

# [[asset]]
# id = "menu_theme"
# kind = "music"
# prompt = "Warm orchestral menu theme, D major, gentle strings"
# loopable = true
# out = "music/menu_theme.ogg"
"""

_MCP_SNIPPET = {
    "mcpServers": {
        "audio-build": {
            "command": "audio-build-mcp",
            "env": {"AUDIO_BUILD_OUTPUT_ROOT": "assets/audio"},
        }
    }
}


def init(directory: Path | str, *, force: bool = False) -> list[Path]:
    """Write a starter manifest and an MCP config snippet. Never holds secrets."""
    base = Path(directory)
    files = {
        base / "audio.toml": _MANIFEST,
        base / "audio-build.mcp.json": json.dumps(_MCP_SNIPPET, indent=2) + "\n",
    }
    existing = [str(path) for path in files if os.path.lexists(path)]
    if existing and not force:
        raise FileExists(f"Already exists: {', '.join(existing)}", hint="Use --force")
    base.mkdir(parents=True, exist_ok=True)
    for path, text in files.items():
        path.unlink(missing_ok=True)  # never write through a symlink
        path.write_text(text, encoding="utf-8")
    return list(files)


def _default_name(kind: str, prompt: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", str(prompt).lower()).strip("_")[:40].rstrip("_")
    return f"{kind}_{slug}" if slug and kind in VALID_KINDS else "audio"


def _format(fmt: str | None, out: str | None, fallback: AudioFormat) -> AudioFormat:
    """Explicit format, else the output name's suffix, else `fallback`."""
    suffix = Path(out).suffix.lstrip(".").lower() if out else ""
    chosen = fmt or (suffix if suffix in VALID_FORMATS else fallback)
    return cast(AudioFormat, chosen)


def _input_file(path: Path | str) -> Path:
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise ValidationError(f"No such file: {path}")
    if source.suffix.lstrip(".").lower() not in VALID_FORMATS:
        raise ValidationError(f"Not a supported audio file: {source.name}")
    if source.stat().st_size > _MAX_INPUT_BYTES:
        raise PostProcessError("Input file is too large", code="audio_too_large")
    return source


def _read_sidecar(source: Path) -> tuple[Provenance | None, tuple[str, ...]]:
    path = sidecar_path(source)
    if not path.is_file():
        return None, ()
    try:
        if path.stat().st_size > _MAX_SIDECAR_BYTES:
            raise ValueError("too large")
        data = json.loads(path.read_text(encoding="utf-8"))["provenance"]
        for name in ("provider", "model", "request_sha256", "license_ref"):
            if not isinstance(data[name], str):
                raise TypeError(name)
        for name in ("prompt", "lyrics", "watermark"):
            if not isinstance(data[name], (str, type(None))):
                raise TypeError(name)
        if data["kind"] is not None and data["kind"] not in VALID_KINDS:
            raise ValueError("kind")
        if data["seed"] is not None and not isinstance(data["seed"], int):
            raise TypeError("seed")
        if not all(isinstance(step, str) for step in data["post_chain"]):
            raise TypeError("post_chain")
        cost = data["cost"]
        if cost["basis"] not in get_args(CostBasis):
            raise ValueError("basis")
        data["cost"] = CostEstimate(cost["usd"], cost["credits"], cost["basis"])
        data["post_chain"] = tuple(data["post_chain"])
        return Provenance(**data), ()
    except (OSError, ValueError, KeyError, TypeError, AudioBuildError):
        return None, (f"ignored unreadable sidecar {path.name}",)


def _provider_json(info: ProviderInfo) -> dict[str, Any]:
    caps = info.capabilities
    return {
        "id": info.id,
        "enabled": info.enabled,
        "ok": info.health.ok,
        "configured": info.health.configured,
        "reason": info.health.reason,
        "kinds": sorted(caps.kinds),
        "formats": sorted(caps.formats),
        "models": {kind: list(models) for kind, models in sorted(caps.models.items())},
        "duration_s": {kind: list(span) for kind, span in sorted(caps.duration_s.items())},
        "image_input": caps.image_input,
        "lyrics": caps.lyrics,
        "seed": caps.seed,
        "offline": caps.offline,
        "watermark": caps.watermark,
        "license_ref": caps.license_ref,
        "auth": caps.auth,
    }
