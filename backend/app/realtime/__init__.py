"""Real-time event bus (Redis pub/sub) shared by the API and the worker."""

CHANNEL_EVENTS = "tv:events"  # worker/API -> browsers
CHANNEL_COMMANDS = "tv:commands"  # API -> worker
KEY_WORKER_HEARTBEAT = "tv:worker:heartbeat"
