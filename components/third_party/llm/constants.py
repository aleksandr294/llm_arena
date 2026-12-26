# The Messages API requires max_tokens, so a value must be sent when the
# caller omitted it. This is the documented exception to "no invented
# defaults" (see the llm-provider-adapters spec); the value actually used is
# reported as effective_max_tokens on the response.
ANTHROPIC_DEFAULT_MAX_TOKENS = 4096

# Legacy Claude families without the tools API.
ANTHROPIC_NO_TOOLS_PREFIXES = ("claude-1", "claude-2", "claude-instant")

# Reasoning models of the first generation reject the tools parameter.
OPENAI_NO_TOOLS_PREFIXES = (
    "o1-mini",
    "o1-preview",
    "gpt-3.5-turbo-instruct",
)
