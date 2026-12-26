"""Constants of MCP server definitions.

A leaf module: it imports only enums, never services, repositories or
models.
"""

from components.mcp_servers.enums import McpAuthType, McpTestFailureKind
from components.third_party.mcp.enums import McpAuthType as ClientAuthType

DEFAULT_TEST_TIMEOUT = 15.0

# Fixed, non-sensitive messages of a failed connection test: the client error
# text may echo server content or credentials, so it is never returned.
FAILURE_MESSAGES = {
    McpTestFailureKind.CONNECTION: "The server could not be reached",
    McpTestFailureKind.AUTH: "The server rejected the credentials",
    McpTestFailureKind.TIMEOUT: "The server did not answer in time",
    McpTestFailureKind.TOOL: "The server reported a tool error",
    McpTestFailureKind.MALFORMED_RESPONSE: (
        "The server sent an unusable response"
    ),
    McpTestFailureKind.URL_REJECTED: "MCP server URL is not allowed",
    McpTestFailureKind.CREDENTIALS_UNAVAILABLE: (
        "Stored credentials are unavailable; set the secrets again"
    ),
}

# PostgreSQL SQLSTATE of a unique constraint violation.
UNIQUE_VIOLATION = "23505"

# Maps the stored auth type to the auth type of the MCP client.
CLIENT_AUTH = {
    McpAuthType.NONE: ClientAuthType.NONE,
    McpAuthType.BEARER: ClientAuthType.BEARER,
    McpAuthType.API_KEY_HEADER: ClientAuthType.HEADER,
    McpAuthType.BASIC: ClientAuthType.BASIC,
}
