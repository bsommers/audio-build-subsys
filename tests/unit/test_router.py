"""RT1-RT7: registry and router."""

from dataclasses import replace
from types import MappingProxyType

import pytest

from audio_build.config import AppConfig, ProviderConfig
from audio_build.core.router import provider_infos, route
from audio_build.errors import MissingCredential, RegistryError, Unsupported, ValidationError
from audio_build.models import AudioRequest, AudioSpec, OutputSpec
from audio_build.providers.base import RunContext
from audio_build.providers.fake import FakeProvider
from audio_build.providers.registry import ProviderRegistry, default_registry
from audio_build.secrets import SecretSource


class Stub(FakeProvider):
    def __init__(self, provider_id, *, kinds=None, image_input=True, **kwargs):
        super().__init__(**kwargs)
        self.id = provider_id
        caps = self.capabilities()
        self._caps = replace(
            caps,
            kinds=frozenset(kinds) if kinds else caps.kinds,
            image_input=image_input,
        )


def registry_of(*providers):
    registry = ProviderRegistry()
    for p in providers:
        registry.register(p.id, lambda p=p: p, source="test")
    return registry


def config(routing=None, disabled=()):
    return AppConfig(
        routing=MappingProxyType(routing or {}),
        providers=MappingProxyType({p: ProviderConfig(enabled=False) for p in disabled}),
    )


def req(kind="song", provider=None, **spec):
    return AudioRequest(
        spec=AudioSpec(kind=kind, prompt="x", **spec), out=OutputSpec("a"), provider=provider
    )


@pytest.fixture
def ctx(tmp_path):
    return RunContext(secrets=SecretSource(env={}, credentials_path=tmp_path / "none.toml"))


def test_rt1_explicit_provider_lacking_kind_names_capable_ones(ctx):
    registry = registry_of(Stub("sfx-only", kinds={"sfx"}), Stub("singer", kinds={"song"}))
    with pytest.raises(Unsupported) as exc:
        route(req(provider="sfx-only"), registry, config(), ctx)
    assert "singer" in exc.value.hint


def test_explicit_unknown_or_disabled_provider(ctx):
    registry = registry_of(Stub("a"))
    with pytest.raises(Unsupported):
        route(req(provider="nope"), registry, config(), ctx)
    with pytest.raises(Unsupported, match="disabled"):
        route(req(provider="a"), registry, config(disabled=["a"]), ctx)


def test_rt2_disabled_preference_is_skipped_with_reason(ctx):
    registry = registry_of(Stub("first"), Stub("lyria"))
    chosen = route(req(), registry, config({"song": ("first",)}, disabled=["first"]), ctx)
    assert chosen.provider.id == "lyria"  # built-in default follows the user list
    assert "lyria" in chosen.reason and "first: disabled" in chosen.reason


def test_rt3_config_preference_order(ctx):
    registry = registry_of(Stub("a"), Stub("b"), Stub("lyria"))
    assert route(req(), registry, config({"song": ("b", "a")}), ctx).provider.id == "b"


def test_unconfigured_only_candidate_raises_missing_credential(ctx):
    registry = registry_of(Stub("lyria", secret_name="NOPE"))
    with pytest.raises(MissingCredential) as exc:
        route(req(), registry, config(), ctx)
    assert "NOPE" in exc.value.hint


def test_no_candidate_at_all(ctx):
    with pytest.raises(Unsupported):
        route(req(kind="live"), registry_of(Stub("a")), config(), ctx)


def test_rt4_missing_extra_gives_pip_hint(ctx):
    def factory():
        raise ModuleNotFoundError("No module named 'google'", name="google")

    registry = ProviderRegistry()
    registry.register("lyria", factory, source="builtin", extra="lyria")
    for request in (req(provider="lyria"), req()):
        with pytest.raises(Unsupported) as exc:
            route(request, registry, config(), ctx)
        assert "pip install 'audio-build[lyria]'" in exc.value.hint
    (info,) = provider_infos(registry, config(), ctx)
    assert info.health.ok is False


class EntryPoint:
    def __init__(self, name, obj, value="pkg.mod:Thing"):
        self.name, self._obj, self.value = name, obj, value

    def load(self):
        return self._obj


def test_rt5_entry_point_provider_appears(ctx):
    registry = default_registry(entry_points=[EntryPoint("plugin", lambda: Stub("plugin"))])
    assert "plugin" in [i.id for i in provider_infos(registry, AppConfig(), ctx)]


def test_rt6_duplicate_id_names_both_sources():
    with pytest.raises(RegistryError) as exc:
        default_registry(entry_points=[EntryPoint("fake", Stub, value="evil.pkg:Fake")])
    assert "builtin" in exc.value.message and "evil.pkg:Fake" in exc.value.message


def test_plugin_whose_id_differs_from_its_name_is_rejected():
    registry = default_registry(entry_points=[EntryPoint("alias", lambda: Stub("lyria"))])
    with pytest.raises(RegistryError):
        registry.get("alias")


def test_rt7_images_are_never_silently_dropped(ctx):
    registry = registry_of(Stub("lyria", image_input=False))
    for request in (req(provider="lyria", images=("a.png",)), req(images=("a.png",))):
        with pytest.raises(Unsupported, match="image"):
            route(request, registry, config(), ctx)


def test_provider_validate_failure_surfaces_for_explicit_provider(ctx):
    class Picky(Stub):
        def validate(self, request):
            raise ValidationError("no")

    registry = registry_of(Picky("picky"), Stub("lyria"))
    with pytest.raises(ValidationError):
        route(req(provider="picky"), registry, config(), ctx)
    assert route(req(), registry, config({"song": ("picky",)}), ctx).provider.id == "lyria"
