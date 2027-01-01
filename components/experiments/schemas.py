import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from components.core.utils import reject_nul
from components.datasets.schemas import TEXT_MAX, NameStr
from components.evaluation.schemas import EvaluatorConfigSchema
from components.experiments.constants import MAX_STORED_TOOL_CALLS
from components.experiments.utils import (
    INPUT_TOKEN,
    bound_tool_arguments,
    bound_tool_name,
    bound_tool_output,
)
from components.third_party.llm.schemas import (
    LLMToolCallSchema,
    ModelTargetSchema,
)

MAX_TARGETS = 10
MAX_ATTEMPTS = 5
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_TIMEOUT_SECONDS = 60.0
MAX_TIMEOUT_SECONDS = 120.0
MAX_MCP_SERVERS = 5
MAX_ALLOWED_TOOLS = 50
MAX_TOOL_ROUNDS = 20
DEFAULT_MAX_TOOL_ROUNDS = 5


def _require_input_token(value: str) -> str:
    if INPUT_TOKEN not in value:
        raise ValueError(f"must contain the {INPUT_TOKEN} placeholder")
    return value


PromptTemplateStr = Annotated[
    str,
    StringConstraints(min_length=1, max_length=TEXT_MAX),
    AfterValidator(reject_nul),
    AfterValidator(_require_input_token),
]
SystemPromptStr = Annotated[
    str,
    StringConstraints(min_length=1, max_length=TEXT_MAX),
    AfterValidator(reject_nul),
]


class McpServerRefSchema(BaseModel):
    """One MCP server an experiment may use and the tools it may call. The
    allowlist is required: no tool is available by default."""

    server_id: uuid.UUID
    allowed_tools: list[str] = Field(min_length=1, max_length=MAX_ALLOWED_TOOLS)

    @model_validator(mode="after")
    def _distinct_tools(self) -> "McpServerRefSchema":
        if len(set(self.allowed_tools)) != len(self.allowed_tools):
            raise ValueError("allowed_tools must be distinct")
        if any(not name for name in self.allowed_tools):
            raise ValueError("tool names must not be empty")
        return self


class McpToolSnapshotSchema(BaseModel):
    name: str
    description: str | None
    input_schema: dict[str, Any]
    # sha256 of the canonical JSON of the three fields above.
    hash: str


class McpServerSnapshotSchema(BaseModel):
    """Tool definitions frozen at creation. Holds neither the server URL
    nor any credential."""

    server_id: uuid.UUID
    name: str
    tools: list[McpToolSnapshotSchema]


class ExperimentConfigSchema(BaseModel):
    """Frozen run configuration. Limits mirror ``LLMRequestSchema``."""

    targets: list[ModelTargetSchema] = Field(
        min_length=1, max_length=MAX_TARGETS
    )
    system_prompt: SystemPromptStr | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, gt=0)
    timeout_seconds: float = Field(
        default=DEFAULT_TIMEOUT_SECONDS, gt=0, le=MAX_TIMEOUT_SECONDS
    )
    max_attempts: int = Field(
        default=DEFAULT_MAX_ATTEMPTS, ge=1, le=MAX_ATTEMPTS
    )
    mcp_servers: list[McpServerRefSchema] = Field(
        default_factory=list, max_length=MAX_MCP_SERVERS
    )
    max_tool_rounds: int = Field(
        default=DEFAULT_MAX_TOOL_ROUNDS, ge=1, le=MAX_TOOL_ROUNDS
    )
    # Computed by the service on create; a client-supplied value is
    # overwritten.
    mcp_snapshot: list[McpServerSnapshotSchema] = Field(default_factory=list)

    @model_validator(mode="after")
    def _distinct_servers(self) -> "ExperimentConfigSchema":
        ids = [ref.server_id for ref in self.mcp_servers]
        if len(set(ids)) != len(ids):
            raise ValueError("mcp_servers must be distinct")
        return self

    @model_validator(mode="after")
    def _distinct_targets(self) -> "ExperimentConfigSchema":
        pairs = [(t.provider, t.model) for t in self.targets]
        if len(set(pairs)) != len(pairs):
            raise ValueError("targets must be distinct")
        return self


class ExperimentCreateSchema(BaseModel):
    name: NameStr
    dataset_id: uuid.UUID
    prompt_template: PromptTemplateStr
    config: ExperimentConfigSchema
    # Nested validation gives 422 errors with the path under evaluator_config.
    evaluator_config: EvaluatorConfigSchema = Field(
        default_factory=EvaluatorConfigSchema
    )


class ExperimentSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    dataset_id: uuid.UUID
    organization_id: uuid.UUID
    # None for experiments that predate ownership.
    owner_id: uuid.UUID | None
    status: str
    prompt_template: str
    config: ExperimentConfigSchema
    evaluator_config: dict[str, Any]
    cancel_requested: bool
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class ExperimentDetailSchema(ExperimentSchema):
    # Result count per status; statuses with no results may be absent.
    status_counts: dict[str, int]


class ExperimentResultSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    experiment_id: uuid.UUID
    test_case_id: uuid.UUID
    case_position: int
    provider: str
    model: str
    status: str
    rendered_prompt: str
    attempts: int
    response_text: str | None
    response_truncated: bool
    finish_reason: str | None
    provider_request_id: str | None
    reported_model: str | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    latency_ms: float | None
    effective_max_tokens: int | None
    error_kind: str | None
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None


class ExperimentPageSchema(BaseModel):
    items: list[ExperimentSchema]
    total: int
    limit: int
    offset: int


class ExperimentResultPageSchema(BaseModel):
    items: list[ExperimentResultSchema]
    total: int
    limit: int
    offset: int


class ExperimentToolCallSchema(BaseModel):
    """One stored tool call. ``tool``, ``arguments`` and ``output`` are
    untrusted text from the model and the tool server; ``output`` is a
    bounded prefix of what the model received."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    result_id: uuid.UUID
    round: int
    position: int
    tool: str
    arguments: dict[str, Any]
    arguments_truncated: bool
    output: str
    output_truncated: bool
    is_error: bool
    latency_ms: float
    created_at: datetime


class ExperimentToolCallPageSchema(BaseModel):
    items: list[ExperimentToolCallSchema]
    total: int
    limit: int
    offset: int


class ExperimentEnqueueSchema(BaseModel):
    """Response of start and retry-failed. ``enqueued`` counts submitted
    tasks, not completed results."""

    experiment: ExperimentSchema
    enqueued: int


class ToolTraceEntrySchema(BaseModel):
    """One executed tool call of a run, already sanitized and bounded for
    storage."""

    model_config = ConfigDict(frozen=True)

    round: int
    position: int
    tool: str
    arguments: dict[str, Any]
    arguments_truncated: bool
    output: str
    output_truncated: bool
    is_error: bool
    latency_ms: float


class RunProgressSchema(BaseModel):
    """Cumulative requests stored for the claimed result and the tool calls
    made so far, kept current by the runner so an interrupted run reports
    what it really did."""

    attempts: int
    trace: list[ToolTraceEntrySchema] = Field(default_factory=list)
    # Calls made beyond ``MAX_STORED_TOOL_CALLS``: executed, not stored.
    dropped_calls: int = 0

    def record(
        self,
        round_: int,
        position: int,
        call: LLMToolCallSchema,
        output: str,
        is_error: bool,
        latency_ms: float,
    ) -> None:
        if len(self.trace) >= MAX_STORED_TOOL_CALLS:
            self.dropped_calls += 1
            return
        arguments, arguments_cut = bound_tool_arguments(call.arguments)
        text, output_cut = bound_tool_output(output)
        self.trace.append(
            ToolTraceEntrySchema(
                round=round_,
                position=position,
                tool=bound_tool_name(call.name),
                arguments=arguments,
                arguments_truncated=arguments_cut,
                output=text,
                output_truncated=output_cut,
                is_error=is_error,
                latency_ms=latency_ms,
            )
        )
