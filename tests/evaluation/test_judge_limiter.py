"""Judge calls draw on the same per-provider limiter as the runner. No
database: ``_evaluate_judge`` is exercised directly."""

import asyncio

import pytest

from components.evaluation.dependencies import build_evaluation_service
from components.evaluation.schemas import EvaluationInput, LlmJudgeEntry
from components.third_party.llm.enums import ProviderName
from components.third_party.llm.limiter import ProviderLimiter
from tests.experiments.helpers import FakeLLM, response


def _entry(provider: ProviderName = ProviderName.OPENAI) -> LlmJudgeEntry:
    return LlmJudgeEntry(
        id="j",
        type="llm_judge",
        criteria="polite",
        provider=provider,
        model="m",
    )


def _data() -> EvaluationInput:
    import uuid

    return EvaluationInput(
        result_id=uuid.uuid4(),
        experiment_id=uuid.uuid4(),
        status="succeeded",
        response_text="hi",
        case_input="q",
        expected_output=None,
        evaluator_config={},
        response_truncated=False,
    )


async def test_judge_concurrency_is_bounded_by_limiter() -> None:
    llm = FakeLLM(delay=0.01)
    llm.handler = None
    llm.script = [response("PASS") for _ in range(10)]
    service = build_evaluation_service(
        llm_service=llm.as_service(), limiter=ProviderLimiter(2)
    )
    await asyncio.gather(
        *(service._evaluate_judge(_entry(), _data()) for _ in range(10))
    )
    assert len(llm.calls) == 10
    assert llm.max_in_flight == 2


async def test_limit_is_shared_between_runner_style_and_judge_calls() -> None:
    limiter = ProviderLimiter(1)
    llm = FakeLLM(delay=0.02)
    service = build_evaluation_service(
        llm_service=llm.as_service(), limiter=limiter
    )
    async with limiter.slot("openai"):
        task = asyncio.ensure_future(service._evaluate_judge(_entry(), _data()))
        await asyncio.sleep(0.05)
        assert llm.calls == []  # the slot is held by "generation"
    await task
    assert len(llm.calls) == 1


async def test_other_provider_is_not_blocked() -> None:
    limiter = ProviderLimiter(1)
    llm = FakeLLM()
    service = build_evaluation_service(
        llm_service=llm.as_service(), limiter=limiter
    )
    async with limiter.slot("openai"):
        await asyncio.wait_for(
            service._evaluate_judge(_entry(ProviderName.ANTHROPIC), _data()),
            1,
        )
    assert len(llm.calls) == 1


def test_limiter_rejects_nonpositive_limit() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        ProviderLimiter(0)
