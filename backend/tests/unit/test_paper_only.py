import pathlib

from app import execution
from app.risk import execution_mode

APP = pathlib.Path(__file__).resolve().parents[2] / "app"


def test_execution_mode_is_constant_paper():
    assert execution.EXECUTION_MODE == "paper"
    assert execution.LIVE_TRADING_AVAILABLE is False
    assert execution_mode() == {"mode": "paper", "live_trading_available": False}


def test_no_setting_can_enable_live_trading():
    config = (APP / "core" / "config.py").read_text().lower()
    assert "live_trading" not in config and "execution_mode" not in config


def test_no_live_broker_order_endpoints_in_codebase():
    # Order-placement endpoints of real brokers must not appear anywhere in the app.
    forbidden = ["/v3/accounts/{", "/v2/orders", "api.alpaca.markets/v2/orders",
                 "submit_order(", "place_order("]
    for path in APP.rglob("*.py"):
        text = path.read_text()
        for needle in forbidden:
            assert needle not in text, f"{needle!r} found in {path}"
