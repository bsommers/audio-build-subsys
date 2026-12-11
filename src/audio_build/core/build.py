"""Manifest-driven builds: plan what is out of date, generate only that, keep a lock."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
from collections.abc import Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from audio_build.config import AppConfig
from audio_build.core.generate import generate, shared_budget, target_names
from audio_build.core.images import load_image
from audio_build.core.paths import atomic_write, check_relative, sidecar_path
from audio_build.core.provenance import request_sha256
from audio_build.core.router import route
from audio_build.core.usage import UsageLedger
from audio_build.errors import AudioBuildError, BudgetExceeded, ManifestError, error_json
from audio_build.models import (
    VALID_FORMATS,
    VALID_KINDS,
    AudioFormat,
    AudioRequest,
    AudioSpec,
    CostEstimate,
    OutputSpec,
)
from audio_build.providers.base import RunContext
from audio_build.providers.registry import ProviderRegistry

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - Python < 3.11
    import tomli as tomllib

LOCK_NAME = "audio.lock.json"
FAILED_EXIT_CODE = 5
_ID = re.compile(r"^[a-z0-9_]{1,64}$")
_TOP = {"schema", "output_root", "max_cost_usd", "defaults", "asset"}
_SPEC_KEYS = {
    "duration_s", "lyrics", "voice", "script", "instrumental", "bpm", "key", "loopable",
    "seed", "images", "variations", "provider_opts",
}  # fmt: skip
_OUT_KEYS = {"fmt", "loudness_lufs", "peak_dbtp", "trim_silence", "sample_rate", "channels"}
_SHARED = _SPEC_KEYS | _OUT_KEYS | {"provider", "model", "max_cost_usd"}
_ASSET_KEYS = _SHARED | {"id", "kind", "prompt", "out"}
_MAX_ASSETS = 500
_MAX_JOBS = 8


@dataclass(frozen=True)
class Asset:
    id: str
    request: AudioRequest


@dataclass(frozen=True)
class Manifest:
    path: Path
    root: Path  # where the assets are written
    max_cost_usd: float | None
    assets: tuple[Asset, ...]


@dataclass(frozen=True)
class PlanItem:
    id: str
    action: str  # "build" | "skip" | "blocked"
    reason: str
    provider: str | None
    model: str | None
    files: tuple[str, ...]
    cost: CostEstimate | None
    digest: str | None = None
    error: Mapping[str, Any] | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "action": self.action,
            "reason": self.reason,
            "provider": self.provider,
            "model": self.model,
            "files": list(self.files),
            "cost": None if self.cost is None else self.cost.to_json(),
            "error": None if self.error is None else dict(self.error),
        }


@dataclass(frozen=True)
class BuildPlan:
    manifest: Path
    root: Path
    items: tuple[PlanItem, ...]
    max_cost_usd: float | None

    @property
    def to_build(self) -> tuple[PlanItem, ...]:
        return tuple(item for item in self.items if item.action == "build")

    @property
    def known_usd(self) -> float:
        return sum(i.cost.usd or 0.0 for i in self.to_build if i.cost is not None)

    @property
    def unknown_cost(self) -> int:
        return sum(1 for i in self.to_build if i.cost is None or i.cost.usd is None)

    def to_json(self) -> dict[str, Any]:
        actions = ("build", "skip", "blocked")
        counts = {a: sum(1 for i in self.items if i.action == a) for a in actions}
        return {
            "schema": 1,
            "manifest": str(self.manifest),
            "output_root": str(self.root),
            "assets": [item.to_json() for item in self.items],
            "to_build": counts["build"],
            "up_to_date": counts["skip"],
            "blocked": counts["blocked"],
            "estimated_usd": self.known_usd,
            "unknown_cost_assets": self.unknown_cost,
            "max_cost_usd": self.max_cost_usd,
        }


@dataclass(frozen=True)
class BuildOutcome:
    id: str
    status: str  # "built" | "skipped" | "failed"
    reason: str
    files: tuple[str, ...] = ()
    error: Mapping[str, Any] | None = None
    warnings: tuple[str, ...] = ()

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "status": self.status,
            "reason": self.reason,
            "files": list(self.files),
            "error": None if self.error is None else dict(self.error),
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True)
class BuildReport:
    manifest: Path
    root: Path
    outcomes: tuple[BuildOutcome, ...]
    estimated_usd: float = 0.0
    notes: tuple[str, ...] = field(default=())

    @property
    def failed(self) -> int:
        return sum(1 for o in self.outcomes if o.status == "failed")

    def to_json(self) -> dict[str, Any]:
        states = ("built", "skipped", "failed")
        count = {s: sum(1 for o in self.outcomes if o.status == s) for s in states}
        return {
            "schema": 1,
            "manifest": str(self.manifest),
            "output_root": str(self.root),
            "assets": [o.to_json() for o in self.outcomes],
            **count,
            "estimated_usd": self.estimated_usd,
            "notes": list(self.notes),
        }


def load_manifest(path: Path | str, *, confine_to: Path | None = None) -> Manifest:
    """Parse and check a manifest. Every problem names the asset it belongs to (B7)."""
    source = Path(path).expanduser().resolve()
    try:
        raw = tomllib.loads(source.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ManifestError(f"Cannot read manifest {source}: {exc.strerror}") from exc
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ManifestError(f"Manifest is not valid TOML: {exc}") from exc
    base = Path(os.path.realpath(source.parent))
    if confine_to is not None and not base.is_relative_to(Path(os.path.realpath(confine_to))):
        raise ManifestError(f"Manifest is outside the allowed folder {confine_to}")

    unknown = sorted(set(raw) - _TOP)
    if unknown:
        raise ManifestError(f"Unknown manifest key: {', '.join(unknown)}")
    if raw.get("schema") != 1:
        raise ManifestError(f"Unsupported manifest schema {raw.get('schema')!r}; this tool reads 1")
    root = _output_root(raw.get("output_root", "."), base)
    cap = raw.get("max_cost_usd")
    if cap is not None and (isinstance(cap, bool) or not isinstance(cap, int | float) or cap < 0):
        raise ManifestError("max_cost_usd must be a number of dollars, 0 or more")

    defaults = _defaults(raw.get("defaults", {}))
    entries = raw.get("asset", [])
    if not isinstance(entries, list) or not entries:
        raise ManifestError("A manifest needs at least one [[asset]]")
    if len(entries) > _MAX_ASSETS:
        raise ManifestError(f"A manifest may hold at most {_MAX_ASSETS} assets")
    assets: list[Asset] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries, 1):
        asset = _asset(entry, index, defaults, base, root)
        if asset.id in seen:
            raise ManifestError(f"Asset id {asset.id!r} is used twice")
        seen.add(asset.id)
        assets.append(asset)
    return Manifest(source, root, None if cap is None else float(cap), tuple(assets))


def plan(
    manifest: Path | str,
    *,
    registry: ProviderRegistry,
    config: AppConfig,
    ctx: RunContext,
    only: Sequence[str] = (),
    force: bool = False,
    max_cost_usd: float | None = None,
    confine_to: Path | None = None,
) -> BuildPlan:
    """What a build would do and what it would cost. Makes no paid call."""
    loaded = load_manifest(manifest, confine_to=confine_to)
    return _plan(loaded, registry, config, ctx, only, force, max_cost_usd)


def build(
    manifest: Path | str,
    *,
    registry: ProviderRegistry,
    config: AppConfig,
    ctx: RunContext,
    ledger: UsageLedger | None = None,
    only: Sequence[str] = (),
    force: bool = False,
    jobs: int = 2,
    max_cost_usd: float | None = None,
    confine_to: Path | None = None,
) -> BuildReport:
    """Generate what is out of date. One asset failing does not stop the others."""
    if not 1 <= jobs <= _MAX_JOBS:
        raise ManifestError(f"jobs must be 1 to {_MAX_JOBS}")
    loaded = load_manifest(manifest, confine_to=confine_to)
    full = _plan(loaded, registry, config, ctx, only, force, max_cost_usd)
    cap = full.max_cost_usd
    if cap is not None:
        if full.unknown_cost:
            raise BudgetExceeded(
                f"A cost cap of ${cap:.2f} is set but {full.unknown_cost} asset(s) cost unknown",
                hint="Remove the cap or build those assets one by one",
            )
        if full.known_usd > cap + 1e-9:
            raise BudgetExceeded(
                f"The build would cost about ${full.known_usd:.2f}, over the ${cap:.2f} cap",
                hint="Raise max_cost_usd, or build part of it with --only",
            )
    ctx = _with_budget(ctx, config)
    lock = _Lock(loaded.root)
    by_id = {asset.id: asset for asset in loaded.assets}
    outcomes: dict[str, BuildOutcome] = {}
    work: list[PlanItem] = []
    for item in full.items:
        if item.action == "build":
            work.append(item)
        elif item.action == "skip":
            outcomes[item.id] = BuildOutcome(item.id, "skipped", item.reason, item.files)
        else:
            outcomes[item.id] = BuildOutcome(item.id, "failed", item.reason, error=item.error)

    stop = threading.Event()

    def one(item: PlanItem) -> BuildOutcome:
        if stop.is_set():  # an interrupt must not let queued assets start
            return BuildOutcome(item.id, "failed", "not started: the build was interrupted")
        try:
            return _build_one(
                by_id[item.id], item, loaded, registry, config, ctx, ledger, lock, force
            )
        except BaseException:
            stop.set()
            raise

    pool = ThreadPoolExecutor(max_workers=jobs)
    futures: dict[str, Future[BuildOutcome]] = {}
    try:
        for item in work:
            futures[item.id] = pool.submit(one, item)
        for item in work:
            outcomes[item.id] = futures[item.id].result()
    except BaseException:  # Ctrl-C: what finished is locked, the rest waits for the next build
        stop.set()
        pool.shutdown(wait=True, cancel_futures=True)
        raise
    pool.shutdown()
    ordered = tuple(outcomes[item.id] for item in full.items)
    return BuildReport(loaded.path, loaded.root, ordered, estimated_usd=full.known_usd)


# --- manifest parsing -------------------------------------------------------------------


def _output_root(value: Any, base: Path) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise ManifestError("output_root must be a folder name")
    try:
        if value != ".":
            check_relative(value)
    except AudioBuildError as exc:
        raise ManifestError(f"output_root {value!r} must stay inside the manifest folder") from exc
    root = Path(os.path.realpath(base / value))
    if not root.is_relative_to(base):
        raise ManifestError(f"output_root {value!r} leaves the manifest folder")
    return root


def _defaults(raw: Any) -> dict[str, dict[str, Any]]:
    """Shared settings: `{"": for all, kind: for that kind}`."""
    if not isinstance(raw, dict):
        raise ManifestError("[defaults] must be a table")
    result: dict[str, dict[str, Any]] = {"": {}}
    for key, value in raw.items():
        if key in VALID_KINDS:
            if not isinstance(value, dict):
                raise ManifestError(f"[defaults.{key}] must be a table")
            _only(value, _SHARED, f"[defaults.{key}]")
            result[key] = dict(value)
        else:
            result[""][key] = value
    _only(result[""], _SHARED, "[defaults]")
    return result


def _only(table: Mapping[str, Any], allowed: set[str], where: str) -> None:
    extra = sorted(set(table) - allowed)
    if extra:
        raise ManifestError(f"Unknown key in {where}: {', '.join(extra)}")


def _asset(
    entry: Any, index: int, defaults: Mapping[str, Mapping[str, Any]], base: Path, root: Path
) -> Asset:
    if not isinstance(entry, dict):
        raise ManifestError(f"Asset {index} must be a table")
    name = entry.get("id")
    if not isinstance(name, str) or not _ID.match(name):
        raise ManifestError(f"Asset {index} needs an id of 1 to 64 characters from a-z, 0-9, _")
    label = f"Asset {name!r}"
    try:
        _only(entry, _ASSET_KEYS, label)
        kind = entry.get("kind")
        if kind not in VALID_KINDS or kind == "live":
            raise ManifestError(f"{label}: kind must be one of {sorted(VALID_KINDS - {'live'})}")
        if "prompt" not in entry:
            raise ManifestError(f"{label}: prompt is required")
        merged: dict[str, Any] = {**defaults[""], **defaults.get(kind, {}), **entry}
        images = merged.get("images", [])
        if not isinstance(images, list) or not all(isinstance(i, str) for i in images):
            raise ManifestError(f"{label}: images must be a list of file names")
        merged["images"] = tuple(_image(i, base, label) for i in images)
        out = merged.get("out") or f"{kind}/{name}"
        fmt = merged.get("fmt") or _suffix_format(out) or "wav"
        request = AudioRequest(
            spec=AudioSpec(
                kind=kind,
                prompt=merged["prompt"],
                **{k: merged[k] for k in _SPEC_KEYS if k in merged},
            ),
            out=OutputSpec(
                path=out,
                fmt=fmt,
                overwrite=False,
                **{k: merged[k] for k in _OUT_KEYS - {"fmt"} if k in merged},
            ),
            provider=merged.get("provider"),
            model=merged.get("model"),
            max_cost_usd=merged.get("max_cost_usd"),
        )
        check_relative(out)
        target_names(out, request.spec.variations)
    except ManifestError:
        raise
    except AudioBuildError as exc:
        raise ManifestError(f"{label}: {exc.message}", hint=exc.hint) from exc
    except (TypeError, ValueError) as exc:
        raise ManifestError(f"{label}: {exc}") from exc
    return Asset(name, request)


def _suffix_format(out: str) -> AudioFormat | None:
    suffix = Path(out).suffix.lstrip(".").lower()
    return suffix if suffix in VALID_FORMATS else None  # type: ignore[return-value]


def _image(name: str, base: Path, label: str) -> str:
    real = Path(os.path.realpath(base / name))
    if not real.is_relative_to(base):
        raise ManifestError(f"{label}: image {name!r} is outside the manifest folder")
    return str(real)


# --- planning ---------------------------------------------------------------------------


def _plan(
    loaded: Manifest,
    registry: ProviderRegistry,
    config: AppConfig,
    ctx: RunContext,
    only: Sequence[str],
    force: bool,
    max_cost_usd: float | None,
) -> BuildPlan:
    ids = {asset.id for asset in loaded.assets}
    missing = sorted(set(only) - ids)
    if missing:
        raise ManifestError(f"--only names no such asset: {', '.join(missing)}")
    known = _Lock(loaded.root).read()
    registered = set(registry.ids())
    for asset in loaded.assets:
        if asset.request.provider not in (None, *registered):
            raise ManifestError(
                f"Asset {asset.id!r}: unknown provider {asset.request.provider!r}",
                hint=f"Providers: {', '.join(sorted(registered))}",
            )
    items = []
    for asset in loaded.assets:
        wanted = not only or asset.id in only
        items.append(_plan_asset(asset, loaded, registry, config, ctx, known, force, wanted))
    cap = max_cost_usd if max_cost_usd is not None else loaded.max_cost_usd
    return BuildPlan(loaded.path, loaded.root, tuple(items), cap)


def _plan_asset(
    asset: Asset,
    loaded: Manifest,
    registry: ProviderRegistry,
    config: AppConfig,
    ctx: RunContext,
    lock: Mapping[str, Any],
    force: bool,
    wanted: bool,
) -> PlanItem:
    req = asset.request
    names = tuple(target_names(_with_suffix(req.out.path, req.out.fmt), req.spec.variations))
    if not wanted:
        return PlanItem(asset.id, "skip", "not selected", None, None, names, None)
    try:
        chosen = route(req, registry, config, ctx)
        provider = chosen.provider
        model = req.model or provider.capabilities().models.get(req.spec.kind, ("unspecified",))[0]
        provider.validate(req)
        hashes = [hashlib.sha256(load_image(i)[1]).hexdigest() for i in req.spec.images]
        digest = request_sha256(req, provider=provider.id, model=model, image_hashes=hashes)
        estimate = provider.estimate(req)
    except AudioBuildError as exc:
        return PlanItem(
            asset.id, "blocked", exc.message, req.provider, req.model, names, None,
            error=error_json(exc, ctx.secrets.redact),
        )  # fmt: skip
    entry = lock.get(asset.id)
    if force:
        reason = "forced"
    elif entry is None:
        reason = "new"
    elif entry.get("hash") != digest:
        reason = "changed"
    elif sorted(entry.get("files", [])) != sorted(names):
        reason = "output names changed"
    elif any(not _present(loaded.root, name) for name in names):
        reason = "output missing"
    else:
        return PlanItem(asset.id, "skip", "up to date", provider.id, model, names, None, digest)
    return PlanItem(asset.id, "build", reason, provider.id, model, names, estimate, digest)


def _with_suffix(path: str, fmt: str) -> str:
    return f"{os.path.splitext(path)[0]}.{fmt}"


def _present(root: Path, name: str) -> bool:
    target = root / name
    return target.is_file() and sidecar_path(target).is_file()


# --- building ---------------------------------------------------------------------------


def _with_budget(ctx: RunContext, config: AppConfig) -> RunContext:
    return replace(ctx, budget=ctx.budget or shared_budget(config))


def _build_one(
    asset: Asset,
    item: PlanItem,
    loaded: Manifest,
    registry: ProviderRegistry,
    config: AppConfig,
    ctx: RunContext,
    ledger: UsageLedger | None,
    lock: _Lock,
    force: bool,
) -> BuildOutcome:
    req = asset.request
    owned = set(lock.read().get(asset.id, {}).get("files", []))
    # Only files this lock already lists may be replaced; anything else is the user's.
    clash = [n for n in item.files if (loaded.root / n).exists() and n not in owned]
    try:
        if clash:
            raise ManifestError(
                f"Asset {asset.id!r}: {clash[0]!r} already exists and was not made by this build",
                hint="Move it, or choose another out",
            )
        request = replace(req, out=replace(req.out, overwrite=bool(owned)))
        results = generate(
            request, registry=registry, root=loaded.root, ctx=ctx, config=config, ledger=ledger
        )
        names = tuple(str(r.path.relative_to(loaded.root)) for r in results)
        lock.update(
            asset.id,
            {
                "hash": item.digest,
                "files": sorted(names),
                "provenance": results[0].provenance.to_json(),
            },
        )
        warnings = tuple(dict.fromkeys(w for r in results for w in r.warnings))
        return BuildOutcome(asset.id, "built", item.reason, names, warnings=warnings)
    except AudioBuildError as exc:
        return BuildOutcome(
            asset.id, "failed", exc.message, error=error_json(exc, ctx.secrets.redact)
        )
    except Exception as exc:  # one broken asset must not stop the rest
        return BuildOutcome(
            asset.id, "failed", f"{type(exc).__name__}", error=error_json(exc, ctx.secrets.redact)
        )


class _Lock:
    """`audio.lock.json`: one entry per asset, rewritten whole and atomically after each build."""

    def __init__(self, root: Path) -> None:
        self.path = root / LOCK_NAME
        self._guard = threading.Lock()

    def read(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            raise ManifestError(
                f"Cannot read {self.path}: {exc}", hint="Delete it to rebuild everything"
            ) from exc
        assets = data.get("assets") if isinstance(data, dict) and data.get("schema") == 1 else None
        if not isinstance(assets, dict):
            raise ManifestError(
                f"{self.path} is not a schema 1 lock", hint="Delete it to rebuild everything"
            )
        return assets

    def update(self, asset_id: str, entry: dict[str, Any]) -> None:
        with self._guard:
            assets = self.read()
            assets[asset_id] = entry
            body = json.dumps({"schema": 1, "assets": assets}, sort_keys=True, indent=2) + "\n"
            self.path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(self.path, body.encode(), overwrite=True)
