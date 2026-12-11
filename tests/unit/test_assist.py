"""assist.draft and assist.review: request shape, validation, one retry, spend records."""

import json
from pathlib import Path

import pytest

pytest.importorskip("google.genai")  # the speech extra needs Python 3.11+

from _gemini_net import Network, error_reply, json_reply, text_reply, wav  # noqa: E402

from audio_build import api  # noqa: E402
from audio_build.assist import Review, draft, review, select_best  # noqa: E402
from audio_build.core.budget import Budget  # noqa: E402
from audio_build.core.usage import UsageLedger  # noqa: E402
from audio_build.errors import BudgetExceeded, ProviderError, ValidationError  # noqa: E402
from audio_build.providers.base import RunContext  # noqa: E402
from audio_build.secrets import SecretSource  # noqa: E402

SCHEMAS = Path(__file__).parents[2] / "schemas"
GOOD_DRAFT = {
    "prompt": "A warm acoustic title theme",
    "bpm": 88,
    "key": "D major",
    "tags": ["cozy"],
    "sections": [{"time": "0:00-0:10", "text": "fingerpicked guitar"}],
    "lyrics": "",
}
GOOD_REVIEW = {
    "score": 4,
    "matches": True,
    "has_vocals": False,
    "artifacts": False,
    "issues": [],
    "summary": "A triumphant fanfare.",
}


@pytest.fixture
def ctx(tmp_path):
    secrets = SecretSource(env={"GEMINI_API_KEY": "k-test"}, credentials_path=tmp_path / "n.toml")
    return RunContext(secrets=secrets)


def schema_ok(name, value):
    import jsonschema

    jsonschema.validate(value, json.loads((SCHEMAS / f"{name}.v1.json").read_text()))


def make_review(score):
    return Review(score, True, False, False, (), "", "m")


def test_draft_request_and_result(ctx):
    net = Network(json_reply(GOOD_DRAFT))
    result = draft("cosy farm title", ctx, instrumental=True, transport=net.transport)
    body = net.sent[0]
    assert body["model"] == "gemini-3.8-flash"
    assert body["response_format"]["mime_type"] == "application/json"
    assert "cosy farm title" in body["input"] and "Instrumental." in body["input"]
    assert result.bpm == 88 and result.lyrics is None
    assert "[0:00-0:10] fingerpicked guitar" in result.full_prompt()
    schema_ok("draft", result.to_json())


def test_draft_needs_only_a_prompt(ctx):
    result = draft("x", ctx, transport=Network(json_reply({"prompt": "p"})).transport)
    assert (result.bpm, result.key, result.tags, result.sections) == (None, None, (), ())
    schema_ok("draft", result.to_json())


def test_a_blank_ask_costs_nothing(ctx):
    net = Network()
    with pytest.raises(ValidationError):
        draft("  ", ctx, transport=net.transport)
    assert net.sent == []


@pytest.mark.parametrize(
    "bad",
    [
        "not json at all",
        json.dumps({"bpm": 90}),
        json.dumps({"prompt": "p", "bpm": 900}),
        json.dumps({"prompt": "p", "bpm": True}),
        json.dumps({"prompt": "p", "sections": [{"time": "0:00"}]}),
        json.dumps({"prompt": "p", "tags": "nope"}),
        json.dumps(["a list"]),
    ],
)
def test_malformed_json_is_asked_for_once_more_then_fails(ctx, bad):
    net = Network(text_reply(bad), text_reply(bad))
    with pytest.raises(ProviderError) as exc:
        draft("x", ctx, transport=net.transport)
    assert len(net.sent) == 2
    assert exc.value.provider == "assist"


def test_one_bad_answer_then_a_good_one_succeeds(ctx):
    net = Network(text_reply("{oops"), json_reply(GOOD_DRAFT))
    assert draft("x", ctx, transport=net.transport).prompt.startswith("A warm")
    assert len(net.sent) == 2


def test_an_http_error_is_not_retried(ctx):
    net = Network(error_reply(503))
    with pytest.raises(ProviderError) as exc:
        draft("x", ctx, transport=net.transport)
    assert exc.value.retryable and len(net.sent) == 1


def test_every_call_is_recorded_and_counted(ctx, tmp_path):
    ledger = UsageLedger(tmp_path / "usage.jsonl")
    budget = Budget(max_calls=3)
    counted = RunContext(secrets=ctx.secrets, budget=budget)
    net = Network(text_reply("{oops"), json_reply(GOOD_DRAFT))
    draft("x", counted, ledger=ledger, transport=net.transport)
    lines = [json.loads(line) for line in (tmp_path / "usage.jsonl").read_text().splitlines()]
    assert [(e["provider"], e["usd"]) for e in lines] == [("assist", None)] * 2  # unknown, not 0
    assert budget.calls == 2


def test_the_call_budget_stops_a_retry(ctx):
    counted = RunContext(secrets=ctx.secrets, budget=Budget(max_calls=1))
    net = Network(text_reply("{oops"), json_reply(GOOD_DRAFT))
    with pytest.raises(BudgetExceeded):
        draft("x", counted, transport=net.transport)
    assert len(net.sent) == 1


def test_review_sends_the_audio_before_the_request(ctx, tmp_path):
    clip = tmp_path / "a.wav"
    clip.write_bytes(wav())
    net = Network(json_reply(GOOD_REVIEW))
    result = review(clip, "a fanfare", ctx, loopable=True, transport=net.transport)
    [turn] = net.sent[0]["input"]
    assert [p["type"] for p in turn["content"]] == ["audio", "text"]
    assert turn["content"][0]["mime_type"] == "audio/wav"
    assert "a fanfare" in turn["content"][1]["text"] and "loop" in turn["content"][1]["text"]
    assert result.score == 4
    schema_ok("review", result.to_json())


@pytest.mark.parametrize(
    "change",
    [{"score": 0}, {"score": 6}, {"score": 4.5}, {"matches": "yes"}, {"issues": "x"}],
)
def test_a_bad_review_is_rejected(ctx, tmp_path, change):
    clip = tmp_path / "a.wav"
    clip.write_bytes(wav())
    bad = json_reply({**GOOD_REVIEW, **change})
    net = Network(bad, bad)
    with pytest.raises(ProviderError):
        review(clip, "x", ctx, transport=net.transport)


def test_review_refuses_before_spending(ctx, tmp_path):
    net = Network()
    (tmp_path / "a.txt").write_text("x")
    for path in (tmp_path / "a.txt", tmp_path / "missing.wav", tmp_path):
        with pytest.raises(ValidationError):
            review(path, "x", ctx, transport=net.transport)
    assert net.sent == []


def test_best_of_n_is_the_top_score_and_ties_go_to_the_lowest_index():
    assert select_best([make_review(3), make_review(5), make_review(5), make_review(2)]) == 1
    assert select_best([make_review(4)] * 3) == 0
    with pytest.raises(ValueError):
        select_best([])


def test_the_key_never_appears_in_an_error(ctx):
    net = Network(error_reply(500, message="boom k-test"))
    with pytest.raises(ProviderError) as exc:
        draft("x", ctx, transport=net.transport)
    assert "k-test" not in f"{exc.value!r} {exc.value.to_dict()}"


def test_api_draft_counts_against_the_shared_budget(ctx, tmp_path):
    from audio_build.config import AppConfig
    from audio_build.providers.registry import ProviderRegistry

    session = api.Session(
        root=tmp_path,
        registry=ProviderRegistry(),
        config=AppConfig(providers={}),
        ctx=RunContext(secrets=ctx.secrets, budget=Budget(max_calls=5)),
        ledger=UsageLedger(tmp_path / "u.jsonl"),
    )
    net = Network(json_reply(GOOD_DRAFT))
    assert api.draft(session, "x", transport=net.transport).bpm == 88
    assert session.ctx.budget.calls == 1
