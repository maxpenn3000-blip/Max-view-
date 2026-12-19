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


def test_market_data_layer_can_only_read():
    # The shared provider HTTP client exposes GET only: no adapter can submit anything.
    from app.marketdata.http import ProviderHTTP

    public = {n for n in vars(ProviderHTTP) if not n.startswith("_")}
    assert public == {"get_json", "get_text", "aclose"}
    for path in [*(APP / "marketdata").rglob("*.py"), *(APP / "news").rglob("*.py")]:
        text = path.read_text()
        for verb in (".post(", ".put(", ".patch(", ".delete(", 'method="POST"'):
            assert verb not in text, f"{verb} in {path}"


def test_no_broker_order_endpoints_anywhere():
    forbidden = ["/orders", "/positions", "/trades", "submit_order(", "place_order("]
    for path in APP.rglob("*.py"):
        text = path.read_text()
        for needle in forbidden:
            assert needle not in text, f"{needle!r} found in {path}"
