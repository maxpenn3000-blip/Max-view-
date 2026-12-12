"""Order execution layer. PAPER ONLY.

There is no live-broker adapter in this codebase. ``EXECUTION_MODE`` is a constant,
not a setting, so no configuration or environment variable can enable real trading.
A live integration would be a separate, explicitly approved project with its own
independent risk controls. Only ``app.risk`` may import this package (import-linter).
"""

from typing import Final, Literal

EXECUTION_MODE: Final[Literal["paper"]] = "paper"
LIVE_TRADING_AVAILABLE: Final[bool] = False
