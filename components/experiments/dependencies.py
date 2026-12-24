"""Wiring of ``ExperimentService``: the one place where it is constructed."""

from sqlalchemy.ext.asyncio import AsyncSession

from components.experiments.service import (
    EnqueueResults,
    ExperimentService,
    McpToolLister,
)
from components.third_party.llm.service import LLMService


def build_experiment_service(
    session: AsyncSession,
    llm_service: LLMService,
    enqueue: EnqueueResults,
    mcp_tools: McpToolLister | None = None,
) -> ExperimentService:
    return ExperimentService(session, llm_service, enqueue, mcp_tools)
