"""G6, G7 and the usage ledger."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest

from audio_build.core.budget import Budget
from audio_build.core.usage import UsageLedger
from audio_build.errors import BudgetExceeded
from audio_build.models import CostEstimate
from audio_build.providers.base import BudgetProtocol


def cost(usd, credits=None):
    return CostEstimate(usd=usd, credits=credits, basis="unknown" if usd is None else "per_track")


def test_g6_request_cap():
    budget = Budget(max_calls=10)
    assert isinstance(budget, BudgetProtocol)
    with pytest.raises(BudgetExceeded):
        budget.check_and_reserve(cost(0.08), max_cost_usd=0.05)
    with pytest.raises(BudgetExceeded) as exc:
        budget.check_and_reserve(cost(None), max_cost_usd=5.0)
    assert exc.value.hint == "cost unknown"
    budget.check_and_reserve(cost(0.08), max_cost_usd=0.08)
    budget.check_and_reserve(cost(None))  # no cap: unknown is allowed
    assert (budget.calls, budget.spent_usd) == (2, pytest.approx(0.08))


def test_total_cap_accumulates():
    budget = Budget(max_calls=100, max_cost_usd=0.2)
    budget.check_and_reserve(cost(0.08))
    budget.check_and_reserve(cost(0.08))
    with pytest.raises(BudgetExceeded):
        budget.check_and_reserve(cost(0.08))
    with pytest.raises(BudgetExceeded):
        budget.check_and_reserve(cost(None))
    assert budget.calls == 2


def test_total_cap_tolerates_float_rounding():
    budget = Budget(max_calls=10, max_cost_usd=0.3)
    for _ in range(3):
        budget.check_and_reserve(cost(0.1))


def test_g7_call_budget():
    budget = Budget(max_calls=3)
    budget.check_and_reserve(cost(0.0), calls=2)
    with pytest.raises(BudgetExceeded):
        budget.check_and_reserve(cost(0.0), calls=2)
    budget.check_and_reserve(cost(0.0))
    with pytest.raises(BudgetExceeded):
        budget.check_and_reserve(cost(0.0))


def test_reservations_are_thread_safe():
    budget = Budget(max_calls=50)

    def attempt(_):
        try:
            budget.check_and_reserve(cost(0.01))
        except BudgetExceeded:
            return 0
        return 1

    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(attempt, range(400))) == 50


def at(*parts):
    return datetime(*parts, tzinfo=timezone.utc).timestamp()


def test_monthly_rollup_across_a_month_boundary(tmp_path):
    now = [at(2026, 12, 31, 23, 59, 59)]
    ledger = UsageLedger(tmp_path / "sub" / "usage.jsonl", clock=lambda: now[0])
    ledger.record("lyria", "lyria-3.5", cost(0.08))
    now[0] = at(2027, 1, 1)
    ledger.record("lyria", "lyria-3.5", cost(0.04))
    ledger.record("gemini-tts", "tts", cost(None))
    january = ledger.month_summary(allowance_usd=100.0)
    assert (january.month, january.calls, january.unknown_cost_calls) == ("2027-01", 2, 1)
    assert january.usd == pytest.approx(0.04)
    assert ledger.month_summary(allowance_usd=100.0, month="2026-12").usd == pytest.approx(0.08)


@pytest.mark.parametrize(("spent", "warned"), [(79.0, False), (80.0, True), (120.0, True)])
def test_warns_at_80_percent(tmp_path, spent, warned):
    ledger = UsageLedger(tmp_path / "u.jsonl", clock=lambda: at(2026, 12, 1))
    ledger.record("lyria", "m", cost(spent))
    summary = ledger.month_summary(allowance_usd=100.0)
    assert summary.fraction == pytest.approx(spent / 100)
    assert bool(summary.warnings) is warned


def test_missing_ledger_and_zero_allowance(tmp_path):
    summary = UsageLedger(tmp_path / "none.jsonl").month_summary(allowance_usd=0.0)
    assert (summary.calls, summary.usd, summary.fraction) == (0, 0.0, None)


def test_damaged_lines_are_reported_and_do_not_swallow_new_records(tmp_path):
    path = tmp_path / "u.jsonl"
    path.write_bytes(b'[]\nnot json\n\xff\n{"ts": "2026-12-01T00:00:00')  # truncated tail
    ledger = UsageLedger(path, clock=lambda: at(2026, 12, 2))
    ledger.record("lyria", "m", cost(1.0))
    summary = ledger.month_summary(allowance_usd=100.0)
    assert (summary.calls, summary.usd) == (1, 1.0)
    assert any("4 unreadable" in w for w in summary.warnings)


def test_concurrent_appends_stay_one_record_per_line(tmp_path):
    ledger = UsageLedger(tmp_path / "u.jsonl", clock=lambda: at(2026, 12, 1))
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda _: ledger.record("lyria", "m" * 200, cost(0.01)), range(200)))
    summary = ledger.month_summary(allowance_usd=100.0)
    assert summary.calls == 200 and not summary.warnings
