"""Real-time event bus (Redis pub/sub) shared by the API and the worker."""

CHANNEL_EVENTS = "tv:events"  # worker/API -> browsers
CHANNEL_COMMANDS = "tv:commands"  # API -> worker
KEY_WORKER_HEARTBEAT = "tv:worker:heartbeat"
KEY_QUOTE_INTEREST = "tv:quotes:interest"  # zset: instrument symbol -> expiry (epoch s)
QUOTE_INTEREST_TTL = 60  # seconds; browsers refresh while a chart is open
LAST_QUOTE_TTL = 300


def key_last_quote(symbol: str) -> str:
    return f"tv:last:{symbol}"
