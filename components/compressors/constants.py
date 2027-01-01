"""Constants of compressor definitions (a leaf module)."""

from components.compressors.enums import CompressorTestFailureKind as Kind

DEFAULT_TIMEOUT = 30.0

# Fixed messages of a failed test: raw error text may echo server content.
FAILURE_MESSAGES = {
    Kind.UNAVAILABLE: "The compression library is not installed",
    Kind.CONNECTION: "The compressor could not be reached",
    Kind.AUTH: "The compressor rejected the credentials",
    Kind.TIMEOUT: "The compressor did not answer in time",
    Kind.MALFORMED_RESPONSE: "The compressor sent an unusable response",
    Kind.TOO_LARGE: "The compressor answer exceeded the size limits",
    Kind.INVALID_REQUEST: "The compressor rejected the request",
    Kind.FAILED: "The compressor reported an error",
    Kind.URL_REJECTED: "Compressor URL is not allowed",
    Kind.CREDENTIALS_UNAVAILABLE: (
        "Stored credentials are unavailable; set the secrets again"
    ),
}

# Sample conversation of a test call.
TEST_MESSAGES = [
    {"role": "user", "content": "Summarize the log below. " + "ok " * 200},
    {"role": "assistant", "content": "Understood."},
]

UNIQUE_VIOLATION = "23505"
