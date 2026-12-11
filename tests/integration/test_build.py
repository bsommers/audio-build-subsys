"""B1-B12 and X5: manifest builds over the fake provider, with a real lock file."""

import json
import logging
import threading
import time
from pathlib import Path
from types import MappingProxyType

import pytest

from audio_build import api
from audio_build.config import AppConfig
from audio_build.core.budget import Budget
from audio_build.core.build import build, load_manifest, plan
from audio_build.core.usage import UsageLedger
from audio_build.errors import BudgetExceeded, ManifestError
from audio_build.models import CostEstimate
from audio_build.providers.base import RunContext
from audio_build.providers.fake import FakeProvider
from audio_build.providers.procedural import ProceduralProvider
from audio_build.providers.registry import ProviderRegistry
from audio_build.secrets import SecretSource

PNG = b"\x89PNG\r\n\x1a\nrest"


class World:
    """A manifest folder, a registry and everything build() needs."""

    def __init__(self, tmp_path, provider=None):
        self.dir = tmp_path / "proj"
        self.dir.mkdir()
        self.use(provider or FakeProvider())
        self.config = AppConfig(providers=MappingProxyType({}))
        self.ctx = RunContext(
            secrets=SecretSource(env={}, credentials_path=tmp_path / "none.toml"),
            budget=Budget(max_calls=500),
            clock=lambda: 0.0,
            sleep=lambda s: None,
            log=logging.getLogger("test"),
        )
        self.ledger = UsageLedger(tmp_path / "usage.jsonl")
        self.manifest = self.dir / "audio.toml"

    def use(self, provider):
        """Swap the fake provider (the registry caches the instance it was given)."""
        self.provider = provider
        self.registry = ProviderRegistry()
        self.registry.register("fake", lambda: provider, source="test")
        self.registry.register("procedural", ProceduralProvider, source="test")

    def write(self, text):
        self.manifest.write_text(text)

    def plan(self, **kw):
        return plan(self.manifest, registry=self.registry, config=self.config, ctx=self.ctx, **kw)

    def build(self, **kw):
        kw.setdefault("jobs", 1)
        return build(
            self.manifest, registry=self.registry, config=self.config, ctx=self.ctx,
            ledger=self.ledger, **kw,
        )  # fmt: skip

    @property
    def lock(self):
        return json.loads((self.dir / "out" / "audio.lock.json").read_text())

    def out(self, name):
        return self.dir / "out" / name


def manifest(*assets, header=""):
    head = 'schema = 1\noutput_root = "out"\n[defaults]\nprovider = "fake"\n' + header
    return head + "".join(assets)


def asset(name, prompt="a cue", kind="music", extra=""):
    return f'\n[[asset]]\nid = "{name}"\nkind = "{kind}"\nprompt = "{prompt}"\n{extra}\n'


THREE = manifest(asset("a"), asset("b", "second"), asset("c", "third"))


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_b1_b2_clean_build_then_nothing_to_do(world):
    world.write(THREE)
    report = world.build()
    assert [o.status for o in report.outcomes] == ["built"] * 3
    assert world.provider.calls == 3
    assert sorted(world.lock["assets"]) == ["a", "b", "c"]
    for name in "abc":
        assert world.out(f"music/{name}.wav").is_file()
        assert world.out(f"music/{name}.wav.audio.json").is_file()
    again = world.build()
    assert [o.status for o in again.outcomes] == ["skipped"] * 3
    assert world.provider.calls == 3


SFX_B = manifest(asset("a"), asset("b", "coin pickup", kind="sfx"), asset("c", "third"))


@pytest.mark.parametrize(
    "edit",
    [
        lambda t: t.replace("coin pickup", "coin pickup, longer"),  # prompt
        lambda t: t.replace('kind = "sfx"', 'kind = "sfx"\nseed = 7'),  # spec
        lambda t: t.replace('kind = "sfx"', 'kind = "sfx"\nloudness_lufs = -14'),  # post
        lambda t: t.replace('id = "b"', 'id = "b"\nprovider = "procedural"'),  # provider
    ],
    ids=["prompt", "spec", "post", "provider"],
)
def test_b3_one_edit_rebuilds_one_asset(world, edit):
    world.write(SFX_B)
    world.build()
    assert world.provider.calls == 3
    world.write(edit(SFX_B))
    report = world.build()
    assert [o.id for o in report.outcomes if o.status == "built"] == ["b"]


def test_b3_image_bytes_rebuild_the_asset(world):
    (world.dir / "bg.png").write_bytes(PNG)
    world.write(manifest(asset("a", extra='images = ["bg.png"]')))
    world.build()
    assert world.build().outcomes[0].status == "skipped"
    (world.dir / "bg.png").write_bytes(PNG + b"changed")
    report = world.build()
    assert report.outcomes[0].status == "built" and report.outcomes[0].reason == "changed"


def test_b4_a_deleted_output_is_rebuilt_in_place(world):
    world.write(THREE)
    world.build()
    world.out("music/b.wav").unlink()
    report = world.build()
    assert [(o.id, o.status) for o in report.outcomes] == [
        ("a", "skipped"), ("b", "built"), ("c", "skipped")
    ]  # fmt: skip
    assert world.provider.calls == 4
    assert world.out("music/b.wav").is_file()


def test_b5_force_and_only(world):
    world.write(THREE)
    world.build()
    assert world.build(only=["c"], force=True).outcomes[2].status == "built"
    assert world.provider.calls == 4
    report = world.build(force=True)
    assert [o.status for o in report.outcomes] == ["built"] * 3
    assert world.provider.calls == 7
    only = world.build(only=["a"])
    assert [o.status for o in only.outcomes] == ["skipped"] * 3  # a is already up to date


def test_b6_plan_makes_no_call_and_gives_reasons_and_costs(world):
    world.write(THREE)
    first = world.plan()
    assert [(i.action, i.reason) for i in first.items] == [("build", "new")] * 3
    assert first.known_usd == 0.0 and first.unknown_cost == 0
    assert world.provider.calls == 0 and not (world.dir / "out").exists()
    world.build()
    assert [i.action for i in world.plan().items] == ["skip"] * 3
    assert world.plan(force=True).to_json()["to_build"] == 3


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (manifest(asset("a"), asset("a")), "'a' is used twice"),
        (manifest(asset("Bad-Id")), "id"),
        (manifest(asset("a", extra="colour = 1")), "Asset 'a'"),
        (manifest(asset("a", extra='out = "../up"')), "'a'"),
        (manifest(asset("a", extra='out = "/abs"')), "'a'"),
        (manifest(asset("a", extra='images = ["../secret.png"]')), "'a': image"),
        (manifest(asset("a", extra="variations = 9")), "'a'"),
        (manifest(asset("a", kind="live")), "'a': kind"),
        (manifest(asset("a", extra='provider = "nope"')), "unknown provider"),
        (manifest(asset("a"), header="surprise = 1\n"), "Unknown key in .defaults."),
        (manifest(asset("a"), header="[defaults.music]\nflavour = 1\n"), "Unknown key"),
        ("schema = 2\n", "schema"),
        ("schema = 1\nbogus = 1\n", "Unknown manifest key"),
        ("schema = 1\n", "at least one"),
        ('schema = 1\noutput_root = "../x"\n[[asset]]\n', "output_root"),
        ("schema = 1\n[[asset]\n", "TOML"),
    ],
)
def test_b7_x5_bad_manifests_name_the_asset(world, text, message):
    (world.dir.parent / "secret.png").write_bytes(PNG)
    world.write(text)
    with pytest.raises(ManifestError, match=message):
        world.plan()
    assert world.provider.calls == 0


def test_b7_only_must_name_an_asset(world):
    world.write(THREE)
    with pytest.raises(ManifestError, match="no such asset: zzz"):
        world.plan(only=["zzz"])


def test_x5_a_symlinked_image_cannot_leave_the_folder(world):
    secret = world.dir.parent / "secret.png"
    secret.write_bytes(PNG)
    (world.dir / "link.png").symlink_to(secret)
    world.write(manifest(asset("a", extra='images = ["link.png"]')))
    with pytest.raises(ManifestError, match="outside the manifest folder"):
        world.plan()


def test_b8_one_failure_does_not_stop_the_others(world):
    world.use(FakeProvider(outcomes=["ok", "filtered", "ok"]))
    world.write(THREE)
    report = world.build()
    assert [o.status for o in report.outcomes] == ["built", "failed", "built"]
    assert report.failed == 1 and report.outcomes[1].error["code"] == "content_filtered"
    assert sorted(world.lock["assets"]) == ["a", "c"]
    world.use(FakeProvider())
    retry = world.build()
    assert [o.status for o in retry.outcomes] == ["skipped", "built", "skipped"]


def test_b8_cli_exits_5_and_prints_the_summary(world, capsys):
    from audio_build.cli import main

    world.use(FakeProvider(outcomes=["filtered"]))
    world.write(manifest(asset("a")))
    session = api.Session(
        root=world.dir, registry=world.registry, config=world.config,
        ctx=world.ctx, ledger=world.ledger,
    )  # fmt: skip
    code = main(["build", str(world.manifest), "--json"], session=session)
    out = json.loads(capsys.readouterr().out)
    assert code == 5 and out["failed"] == 1
    code = main(["plan", str(world.manifest)], session=session)
    assert code == 0 and "to build" in capsys.readouterr().out


class Interrupting(FakeProvider):
    def generate(self, req, ctx):
        if self.calls == 1:
            self.calls += 1
            raise KeyboardInterrupt
        return super().generate(req, ctx)


def test_b9_interrupt_then_resume_does_only_the_rest(world):
    world.use(Interrupting())
    world.write(THREE)
    with pytest.raises(KeyboardInterrupt):
        world.build()
    assert sorted(world.lock["assets"]) == ["a"]
    world.use(FakeProvider())
    report = world.build()
    assert [o.status for o in report.outcomes] == ["skipped", "built", "built"]
    assert world.provider.calls == 2


class Slow(FakeProvider):
    def __init__(self):
        super().__init__()
        self.now = self.peak = 0
        self.guard = threading.Lock()

    def generate(self, req, ctx):
        with self.guard:
            self.now += 1
            self.peak = max(self.peak, self.now)
        time.sleep(0.05)
        try:
            return super().generate(req, ctx)
        finally:
            with self.guard:
                self.now -= 1


def test_b10_jobs_bound_concurrency_and_the_lock_survives(world):
    world.use(Slow())
    world.write(manifest(*(asset(f"a{i}", f"cue {i}") for i in range(6))))
    report = world.build(jobs=2)
    assert report.failed == 0 and world.provider.peak == 2
    assert sorted(world.lock["assets"]) == [f"a{i}" for i in range(6)]


class Costly(FakeProvider):
    usd: float | None = 1.0

    def estimate(self, req):
        return CostEstimate(usd=self.usd, credits=None, basis="per_track")


def test_b11_a_plan_over_the_cap_is_refused_before_any_call(world):
    world.use(Costly())
    world.write(manifest(*(asset(f"a{i}", f"cue {i}") for i in range(3)), header="")
                .replace("schema = 1\n", "schema = 1\nmax_cost_usd = 2.5\n"))
    assert world.plan().known_usd == 3.0
    with pytest.raises(BudgetExceeded, match="over the \\$2.50 cap"):
        world.build()
    assert world.provider.calls == 0
    assert world.build(only=["a0", "a1"]).failed == 0  # 2 assets fit under the cap
    assert world.provider.calls == 2
    with pytest.raises(BudgetExceeded):
        world.build(max_cost_usd=0.5, force=True)  # the override beats the manifest


def test_b11_a_cap_with_an_unknown_cost_is_refused(world):
    world.use(Costly())
    world.provider.usd = None
    world.write(manifest(asset("a")).replace("schema = 1\n", "schema = 1\nmax_cost_usd = 5\n"))
    with pytest.raises(BudgetExceeded, match="cost unknown"):
        world.build()
    assert world.provider.calls == 0


def test_b12_each_asset_goes_to_its_own_provider(world):
    world.write(
        manifest(
            asset("a"),
            asset("beep", "coin pickup", kind="sfx", extra='provider = "procedural"'),
        )
    )
    report = world.build()
    assert report.failed == 0
    assert world.lock["assets"]["a"]["provenance"]["provider"] == "fake"
    assert world.lock["assets"]["beep"]["provenance"]["provider"] == "procedural"


def test_a_file_the_build_did_not_make_is_never_overwritten(world):
    world.write(manifest(asset("a")))
    target = world.out("music/a.wav")
    target.parent.mkdir(parents=True)
    target.write_bytes(b"precious")
    report = world.build()
    assert report.outcomes[0].status == "failed"
    assert "not made by this build" in report.outcomes[0].reason
    assert target.read_bytes() == b"precious"
    assert world.provider.calls == 0


def test_defaults_merge_in_order_and_out_follows_the_format(world):
    world.write(
        manifest(
            asset("a"),
            asset("b", extra='out = "x/y.wav"'),
            header="[defaults.music]\nbpm = 90\n",
        )
    )
    loaded = load_manifest(world.manifest)
    assert [a.request.spec.bpm for a in loaded.assets] == [90, 90]
    assert [a.request.out.path for a in loaded.assets] == ["music/a", "x/y.wav"]


def test_the_lock_is_stable_and_free_of_secrets(world):
    world.ctx = RunContext(
        secrets=SecretSource(env={"FAKE_KEY": "sk-secret-1234567"}, credentials_path=Path("/x")),
        budget=world.ctx.budget, clock=world.ctx.clock, sleep=world.ctx.sleep,
    )  # fmt: skip
    world.write(THREE)
    world.build()
    text = (world.dir / "out" / "audio.lock.json").read_text()
    assert "sk-secret" not in text and text.endswith("\n")
    assert text == json.dumps(json.loads(text), sort_keys=True, indent=2) + "\n"


def test_a_damaged_lock_is_reported_not_ignored(world):
    world.write(manifest(asset("a")))
    world.build()
    (world.dir / "out" / "audio.lock.json").write_text("{nope")
    with pytest.raises(ManifestError, match="audio.lock.json") as exc:
        world.plan()
    assert "Delete it" in exc.value.hint


def test_the_shipped_examples_parse_and_the_offline_one_builds(tmp_path):
    examples = Path(__file__).parents[2] / "examples"
    assert len(load_manifest(examples / "audio.toml").assets) == 3
    work = tmp_path / "ex"
    work.mkdir()
    (work / "game-sfx.toml").write_text((examples / "game-sfx.toml").read_text())
    session = api.Session(
        root=work,
        registry=api.default_registry(entry_points=()),
        config=AppConfig(providers=MappingProxyType({})),
        ctx=RunContext(secrets=SecretSource(env={}, credentials_path=tmp_path / "n.toml")),
        ledger=UsageLedger(tmp_path / "u.jsonl"),
    )
    report = api.build(session, work / "game-sfx.toml")
    assert report.failed == 0 and len(report.outcomes) == 3
    files = sorted(p.name for p in (work / "game-sfx-out" / "sfx").glob("*.wav"))
    assert files == ["click_1.wav", "click_2.wav", "click_3.wav", "coin.wav", "jump.wav"]
    again = api.build(session, work / "game-sfx.toml")
    assert [o.status for o in again.outcomes] == ["skipped"] * 3
