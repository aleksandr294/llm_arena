"""Constants of the metrics export.

A leaf module: it imports nothing from services, repositories or models.
"""

# Result rows read per keyset-paginated batch of an export.
EXPORT_BATCH_SIZE = 500
# Results whose full trace is held in memory at once (each trace is at most
# ``MAX_STORED_TOOL_CALLS`` bounded entries).
TRACE_CHUNK_SIZE = 20
