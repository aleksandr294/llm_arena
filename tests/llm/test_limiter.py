"""Shared per-provider limiter: judge calls and the runner count against
the same limit. No database."""

import asyncio
import uuid
from typing import Any, cast

import pytest

from components.evaluation.schemas import EvaluationInput, LlmJudgeEntry
from components.evaluation.service import EvaluationService
from components.third_party.llm.enums import ProviderName
from components.third_party.llm.limiter import ProviderLimiter


class _Response:
    text = "PASS"


class _TrackingLLM:
    def __init__(self) -> None:
        self.active = 0
        self.peak = 0

    async def generate(self, *args: Any, **kwargs: Any) -> _Response:
        self.active += 1
        self.peak = max(self.peak, self.active)
        await asyncio.sleep(0.01)
        self.active -= 1
        return _Response()


def _entry() -> LlmJudgeEntry:
    return LlmJudgeEntry(
        id="j",
        type="llm_judge",
        criteria="polite",
        provider=ProviderName.OPENAI,
        model="m",
    )


def _data() -> EvaluationInput:
    return EvaluationInput(
        result_id=uuid.uuid4(),
        experiment_id=uuid.uuid4(),
        status="succeeded",
        response_text="out",
        case_input="in",
        expected_output=None,
        evaluator_config={},
        response_truncated=False,
    )


def _service(llm: _TrackingLLM, limiter: ProviderLimiter) -> EvaluationService:
    return EvaluationService(llm_service=cast(Any, llm), limiter=limiter)


def test_limiter_rejects_non_positive_limit() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        ProviderLimiter(0)


async def test_judge_concurrency_is_bounded() -> None:
    llm = _TrackingLLM()
    service = _service(llm, ProviderLimiter(2))
    await asyncio.gather(
        *(service._evaluate_judge(_entry(), _data()) for _ in range(10))
    )
    assert llm.peak == 2


async def test_limit_is_shared_with_other_holders() -> None:
    """A slot held by the runner leaves no room for a judge call."""
    limiter = ProviderLimiter(1)
    llm = _TrackingLLM()
    service = _service(llm, limiter)
    async with limiter.slot("openai"):
        task = asyncio.create_task(service._evaluate_judge(_entry(), _data()))
        await asyncio.sleep(0.05)
        assert llm.peak == 0
        assert not task.done()
    await task
    assert llm.peak == 1


async def test_providers_do_not_block_each_other() -> None:
    limiter = ProviderLimiter(1)
    llm = _TrackingLLM()
    service = _service(llm, limiter)
    async with limiter.slot("anthropic"):
        await asyncio.wait_for(
            service._evaluate_judge(_entry(), _data()), timeout=1
        )
