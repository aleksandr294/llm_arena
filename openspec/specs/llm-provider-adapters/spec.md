# llm-provider-adapters Specification

## Purpose

Defines how the platform sends a request to an LLM provider and receives a provider-independent result or error, so experiments can compare models without provider-specific logic.

## Requirements

### Requirement: Provider and model chosen per call
The system SHALL select the provider and model from the configuration supplied with each request, and SHALL NOT depend on a process-wide default provider or model.

#### Scenario: Two providers in one process
- **WHEN** one request targets an OpenAI model and another targets an Anthropic model
- **THEN** each is sent to its own provider and neither affects the other

#### Scenario: Unsupported provider
- **WHEN** a request names a provider the system does not support
- **THEN** it fails with an error that names the provider and sends nothing

### Requirement: Normalized response
The system SHALL return, for a successful request, the generated text, the provider name, the requested model, the model name reported by the provider, the finish reason and the provider request id, in the same shape for every provider.

#### Scenario: Same shape across providers
- **WHEN** the same prompt is sent to OpenAI and to Anthropic
- **THEN** both responses expose the same fields

#### Scenario: Request id unavailable
- **WHEN** the provider returns no request id
- **THEN** the request id is null

### Requirement: Token usage reported as measured or unknown
The system SHALL report input, output and total token counts exactly as the provider returns them, and SHALL set any count the provider does not return to null.

#### Scenario: Usage returned
- **WHEN** the provider reports 12 input and 30 output tokens
- **THEN** the response contains 12 input and 30 output tokens

#### Scenario: Usage missing
- **WHEN** the provider response has no usage data
- **THEN** all token counts are null, not zero

### Requirement: Measured latency
The system SHALL report the elapsed time of the provider call in milliseconds, measured by the system, for every successful response.

#### Scenario: Latency present
- **WHEN** a request completes
- **THEN** the response contains a non-negative latency in milliseconds

### Requirement: Request parameters
The system SHALL accept a prompt, an optional system prompt, an optional temperature, an optional maximum output length and a timeout, and SHALL reject an empty prompt, a non-positive timeout or maximum output length, or a temperature outside 0 to 2 before contacting the provider.

#### Scenario: Empty prompt
- **WHEN** a request has an empty prompt
- **THEN** it is rejected and no provider call is made

#### Scenario: Optional parameters omitted
- **WHEN** temperature and maximum output length are omitted
- **THEN** the provider's defaults apply and no value is invented, except where the provider requires a value

#### Scenario: Provider requires a maximum output length
- **WHEN** a request to a provider that requires a maximum output length omits it
- **THEN** the system applies a documented fallback and the response reports the effective maximum output length used

### Requirement: Normalized errors
The system SHALL convert provider failures into one error type carrying a kind (timeout, rate_limit, authentication, invalid_request, server_error, malformed_response, connection or unknown), the provider name, a retryable flag and, when available, the provider request id and retry-after delay. A retry-after value that is not a finite non-negative number SHALL be treated as absent.

#### Scenario: Rate limited
- **WHEN** the provider answers with a rate-limit error
- **THEN** the error kind is rate_limit and it is marked retryable

#### Scenario: Authentication failure
- **WHEN** the provider rejects the API key
- **THEN** the error kind is authentication and it is marked not retryable

#### Scenario: Timeout
- **WHEN** the provider does not answer within the request timeout
- **THEN** the error kind is timeout and it is marked retryable

#### Scenario: Malformed response
- **WHEN** the provider returns a response with no usable text content
- **THEN** the error kind is malformed_response

#### Scenario: Connection failure
- **WHEN** the connection to the provider cannot be established or is dropped
- **THEN** the error kind is connection and it is marked retryable

#### Scenario: Infinite retry-after
- **WHEN** the provider sends a retry-after header of inf or nan
- **THEN** the error carries no retry-after delay

### Requirement: Secure API key handling
The system SHALL read provider API keys only from configuration, SHALL fail with a clear error when the key for the chosen provider is not configured, and SHALL NOT write API keys or prompt and response content to logs or error messages.

#### Scenario: Key not configured
- **WHEN** a request targets a provider whose API key is not set
- **THEN** it fails with an error naming the missing setting and sends nothing

#### Scenario: Key not exposed
- **WHEN** settings are printed or a provider error is raised
- **THEN** the API key does not appear in the output

### Requirement: Temperature reaches the provider
The system SHALL deliver a requested temperature to the provider with the value the caller gave, through every adapter, without the call being rejected by the provider's client library.

#### Scenario: Temperature requested from Anthropic
- **WHEN** a request with a temperature is sent to an Anthropic model
- **THEN** the call is made without a client-side error and the provider receives that temperature in the request

#### Scenario: Temperature omitted
- **WHEN** a request without a temperature is sent to an Anthropic model
- **THEN** no temperature is sent and the provider's default applies

#### Scenario: Call arguments match the client library
- **WHEN** an adapter builds a provider call for a request with every optional parameter set
- **THEN** every named argument it passes is accepted by the installed client library's method signature

### Requirement: Usage kept when no text is returned
The system SHALL keep the finish reason and the provider-reported token usage on the malformed_response error raised for an empty completion, and the experiment result SHALL store them when present.

#### Scenario: Reasoning model exhausts max tokens
- **WHEN** a model returns empty content with finish reason length and reports usage
- **THEN** the failed result stores the finish reason and the reported token counts

#### Scenario: Usage not reported
- **WHEN** the provider reports no usage for an empty completion
- **THEN** the stored token counts are unknown, not zero

### Requirement: Cached input tokens are counted
The system SHALL report Anthropic input tokens as the sum of regular, cache creation and cache read input tokens when the provider reports them, and as the regular count alone otherwise.

#### Scenario: Cache read present
- **WHEN** Anthropic reports 10 input tokens and 90 cache read tokens
- **THEN** the normalized input token count is 100

### Requirement: Optional time to first token
The system SHALL, when streaming measurement is enabled, return the elapsed milliseconds from sending the request to the first non-empty text chunk on the normalized response, and SHALL leave it unknown when streaming is disabled or no text chunk arrived. The text, finish reason, usage and request id SHALL be identical to the non-streaming result.

#### Scenario: Streaming enabled
- **WHEN** a request completes with streaming measurement on
- **THEN** the response has a non-negative time to first token that is not greater than the latency

#### Scenario: Streaming disabled
- **WHEN** a request completes with streaming measurement off
- **THEN** the time to first token is unknown

#### Scenario: Stream fails midway
- **WHEN** the stream is dropped after the first chunk
- **THEN** the error is normalized like any other provider failure and no partial text is returned
