"""Constants of experiment execution and of the stored tool-call trace.

A leaf module: it imports nothing from services, repositories or models.
"""

# Error kinds set by the runner itself (provider errors use ``LLMErrorKind``).
KIND_CONFIGURATION = "configuration"
KIND_INTERNAL = "internal"
KIND_INTERRUPTED = "interrupted"
KIND_TIMEOUT = "timeout"
KIND_TOOL_ROUNDS = "tool_rounds_exceeded"
# Stored output of a tool call cut by the run deadline.
DEADLINE_TOOL_OUTPUT = "Tool call cut by the run deadline"
JITTER_MAX_SECONDS = 0.5
HOOK_TIMEOUT_SECONDS = 10.0
# Column sizes of experiment_results; provider values are untrusted.
FINISH_REASON_MAX = 64
IDENTIFIER_MAX = 255
# Appended to a stored response that was cut at the size limit.
TRUNCATION_MARKER = "\n[... response truncated ...]"

# Bounds of the stored tool-call trace. Tool output and arguments are
# untrusted; the model itself received up to 20 000 characters of output
# (see ``experiments/tools.py``), the trace keeps a prefix.
MAX_STORED_TOOL_CALLS = 100
MAX_STORED_TOOL_OUTPUT_CHARS = 4_000
MAX_STORED_TOOL_ARGUMENTS_CHARS = 4_000
TOOL_NAME_MAX = 255
TOOL_OUTPUT_TRUNCATION_MARKER = "\n[... tool output truncated ...]"
# Key of the stored arguments when they were cut.
ARGUMENTS_PREVIEW_KEY = "truncated_preview"
