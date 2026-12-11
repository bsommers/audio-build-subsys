"""Route, check, generate, process and save. Refusals happen before spending."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from audio_build.config import AppConfig, load_config
from audio_build.core.audio import probe_audio
from audio_build.core.budget import Budget
from audio_build.core.images import load_image
from audio_build.core.paths import OutputRoot, atomic_write, sidecar_path
from audio_build.core.post import PostResult, needs_processing, process
from audio_build.core.provenance import build_provenance, request_sha256
from audio_build.core.router import route
from audio_build.core.usage import UsageLedger
from audio_build.errors import (
    FileExists,
    NoAudioReturned,
    PostProcessError,
    ProviderError,
    Unsupported,
    ValidationError,
)
from audio_build.models import (
    AudioFormat,
    AudioRequest,
    AudioResult,
    CostEstimate,
    Provenance,
    RawAudio,
)
from audio_build.providers.base import BudgetProtocol, Provider, RunContext
from audio_build.providers.registry import ProviderRegistry, default_registry
from audio_build.secrets import SecretSource

_RETRY_COST = CostEstimate(usd=0.0, credits=None, basis="free")  # counts the call only
_process_budget: Budget | None = None


def generate(
    req: AudioRequest,
    *,
    registry: ProviderRegistry | None = None,
    root: Path | str | None = None,
    ctx: RunContext | None = None,
    config: AppConfig | None = None,
    ledger: UsageLedger | None = None,
) -> list[AudioResult]:
    """Generate the request's audio under `root` (default: the working directory)."""
    config = config or load_config()
    registry = registry or default_registry()
    ctx = ctx or RunContext(secrets=SecretSource())
    budget = ctx.budget or _shared_budget(config)
    ledger = ledger or UsageLedger()

    _refuse_unimplemented(req)
    chosen = route(req, registry, config, ctx)
    provider = chosen.provider
    caps = provider.capabilities()
    # The provider is asked for a format it has; post-processing converts the rest.
    native: AudioFormat = req.out.fmt
    if native not in caps.formats:
        native = "wav" if "wav" in caps.formats else min(caps.formats)
    needs_ffmpeg = {req.out.fmt, native} != {"wav"} or req.out.sample_rate is not None
    if needs_ffmpeg and shutil.which("ffmpeg") is None:
        raise PostProcessError(
            f"ffmpeg is required for {req.out.fmt} output and resampling",
            code="ffmpeg_missing",
            hint="Install ffmpeg",
        )
    model = req.model or caps.models.get(req.spec.kind, ("unspecified",))[0]
    images = [hashlib.sha256(load_image(i)[1]).hexdigest() for i in req.spec.images]
    digest = request_sha256(req, provider=provider.id, model=model, image_hashes=images)
    targets = _targets(req, OutputRoot(root if root is not None else Path.cwd()))

    estimate = provider.estimate(req)
    budget.check_and_reserve(estimate, max_cost_usd=req.max_cost_usd, calls=req.spec.variations)
    asked = replace(req, out=replace(req.out, fmt=native))
    raws = _call(provider, asked, ctx, budget)

    warnings = [chosen.reason]
    if estimate.basis != "free":
        try:
            ledger.record(provider.id, model, estimate)
        except OSError as exc:
            warnings.append(f"usage was not recorded: {exc}")

    usable = [(target, raw) for target, raw in zip(targets, raws, strict=False) if raw.data]
    if not usable:
        raise NoAudioReturned(f"{provider.id} returned no audio", provider=provider.id)
    if len(usable) < len(targets):
        warnings.append(f"{provider.id} returned {len(usable)} of {len(targets)} variations")
    finished = [(target, raw, _finish(raw, req, native, provider.id)) for target, raw in usable]

    cost = _per_file(estimate, len(finished))
    results = []
    for target, raw, done in finished:
        info = done.info
        notes = [*warnings, *(f"filtered: {reason}" for reason in raw.filtered), *done.warnings]
        if info.clipped:
            notes.append("audio is clipped at full scale")
        provenance = build_provenance(
            req,
            raw,
            caps,
            provider=provider.id,
            model=model,
            digest=digest,
            cost=cost,
            timestamp=ctx.clock(),
            post_chain=done.chain,
        )
        result = AudioResult(
            path=target,
            fmt=info.fmt,
            duration_s=info.duration_s,
            sample_rate=info.sample_rate,
            channels=info.channels,
            peak_dbfs=info.peak_dbfs,
            loudness_lufs=done.loudness_lufs,
            clipped=info.clipped,
            provenance=_redacted(provenance, ctx.secrets),
            sidecar=sidecar_path(target),
            warnings=tuple(ctx.secrets.redact(n) for n in notes),
        )
        _save(result, done.data, overwrite=req.out.overwrite)
        results.append(result)
    return results


def _shared_budget(config: AppConfig) -> Budget:
    """One call budget per process, so a looping agent cannot reset it (G6)."""
    global _process_budget
    if _process_budget is None:
        _process_budget = Budget(max_calls=config.max_calls)
    return _process_budget


def _refuse_unimplemented(req: AudioRequest) -> None:
    asked = {
        "draft": req.spec.draft,
        "review": req.spec.review,
    }
    names = [name for name, wanted in asked.items() if wanted]
    if names:
        raise Unsupported(f"Not available yet: {', '.join(names)}")


def _targets(req: AudioRequest, root: OutputRoot) -> list[Path]:
    """Resolve every output and its sidecar before spending, so a clash costs nothing."""
    out, count = req.out, req.spec.variations
    names = [out.path]
    if count > 1:
        if out.path.endswith(("/", os.sep)):
            raise ValidationError(f"Output path must name a file: {out.path!r}")
        base, ext = os.path.splitext(out.path)
        names = [f"{base}_{index}{ext}" for index in range(1, count + 1)]
    targets = [root.resolve(name, out.fmt, overwrite=out.overwrite) for name in names]
    for target in targets:
        if not out.overwrite and os.path.lexists(sidecar_path(target)):
            raise FileExists(f"Output already exists: {sidecar_path(target)}")
    return targets


def _call(
    provider: Provider, req: AudioRequest, ctx: RunContext, budget: BudgetProtocol
) -> Sequence[RawAudio]:
    policy = ctx.retry
    attempt = 1
    while True:
        try:
            return provider.generate(req, ctx)
        except ProviderError as exc:
            if not exc.retryable or attempt >= policy.max_attempts:
                raise
        ctx.sleep(policy.base_delay_s * policy.backoff_factor ** (attempt - 1))
        budget.check_and_reserve(_RETRY_COST, calls=req.spec.variations)
        attempt += 1


def _finish(raw: RawAudio, req: AudioRequest, native: AudioFormat, provider_id: str) -> PostResult:
    """Measure the audio, applying whatever processing was asked for."""
    if raw.fmt != native:
        raise ProviderError(
            f"{provider_id} returned {raw.fmt}, not {native}",
            code="format_mismatch",
            provider=provider_id,
        )
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"source.{raw.fmt}"
        path.write_bytes(raw.data)
        source = probe_audio(path)
    if not needs_processing(req.out, raw.fmt, loopable=req.spec.loopable):
        return PostResult(raw.data, source, None, (), ())
    done = process(raw.data, raw.fmt, req.out, loopable=req.spec.loopable, bpm=req.spec.bpm)
    if source.clipped:  # processing can hide clipping but not undo it (D11)
        done = replace(done, info=replace(done.info, clipped=True))
    return done


def _per_file(estimate: CostEstimate, files: int) -> CostEstimate:
    return CostEstimate(
        usd=None if estimate.usd is None else estimate.usd / files,
        credits=None if estimate.credits is None else estimate.credits / files,
        basis=estimate.basis,
    )


def _redacted(provenance: Provenance, secrets: SecretSource) -> Provenance:
    return replace(
        provenance,
        prompt=secrets.redact(provenance.prompt),
        lyrics=None if provenance.lyrics is None else secrets.redact(provenance.lyrics),
    )


def _save(result: AudioResult, data: bytes, *, overwrite: bool) -> None:
    """Both files or neither: no audio without provenance (G8)."""
    atomic_write(result.path, data, overwrite=overwrite)
    try:
        sidecar = json.dumps(result.to_json(), sort_keys=True, indent=2) + "\n"
        atomic_write(result.sidecar, sidecar.encode(), overwrite=overwrite)
    except BaseException:
        result.path.unlink(missing_ok=True)
        raise
