"""Offline tests - no network, no credentials. Run: python -m pytest -q"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.update({
    "XTS_ROOT_URL": "https://xts.example", "XTS_MARKET_API_KEY": "k", "XTS_MARKET_API_SECRET": "s",
    "KOTAK_CONSUMER_KEY": "ck", "KOTAK_MOBILE": "+910000000000", "KOTAK_UCC": "U1", "KOTAK_MPIN": "000000",
    "DRY_RUN": "true", "MAX_ORDER_QTY": "1000", "MAX_ORDER_VALUE": "100000",
})

import pandas as pd  # noqa: E402
import pytest  # noqa: E402

from core import kotak_broker as kbmod  # noqa: E402
from core import xts_data as xd  # noqa: E402
from core.instrument_map import InstrumentMapper  # noqa: E402
from core.kotak_broker import KotakBroker, OrderRequest, RiskError  # noqa: E402

FO_OPT = ("NSEFO|61203|2|BANKNIFTY|BANKNIFTY25SEP34500CE|OPTIDX|BANKNIFTY-OPTIDX|2527300061203|"
          "22358.55|19300.95|901|0.05|35|1|-1|Nifty Bank|2025-09-30T14:30:00|34500|3|"
          "BANKNIFTY 30SEP2025 CE 34500|1|1|BANKNIFTY25SEP34500CE")
FO_FUT = ("NSEFO|13618865|4|BANKNIFTY|BANKNIFTY25SEP25OCTFUT|FUTIDX|BANKNIFTY-FUTIDX|2100113618865|"
          "1109.6|-1109.6|901|0.2|35|1|-1||2025-09-30T14:30:00|BANKNIFTY 30SEP28OCT SPD|1|1|BANKNIFTY25SEP25OCTFUT")
CM_EQ = ("NSECM|13035|8|SAFARI|SAFARI-EQ|EQ|SAFARI-EQ|1100100013035|2702.6|1801.8|44388|0.1|1|1|SAFARI|"
         "INE429E01023|1|1|SAFARI IND (INDIA) LTD-EQ|0|-1|-1")


def test_parse_master_layouts():
    df = xd.parse_master("\n".join([FO_OPT, FO_FUT, CM_EQ]))
    opt, fut, eq = df.iloc[0], df.iloc[1], df.iloc[2]
    assert (opt.Strike, opt.OptionType, opt.LotSize) == (34500, "CE", 35)
    assert fut.OptionType == "FUT" and pd.isna(fut.Strike)
    assert eq.ExchangeInstrumentID == 13035 and eq.DisplayName.startswith("SAFARI")


def test_parse_ohlc():
    df = xd.parse_ohlc("1765531800|100|101|99|100.5|1200|0|,1765531860|100.5|102|100|101|800|0|,")
    assert list(df.columns) == ["timestamp", "open", "high", "low", "close", "volume", "oi"]
    assert len(df) == 2 and df.close.iloc[-1] == 101


class FakeXTS:
    def __init__(self, *a, **k):
        self.token = None
        self.calls = 0

    def _set_common_variables(self, t, u, i):
        self.token = t

    def marketdata_login(self):
        return {"type": "success", "result": {"token": "T", "userID": "U"}}

    def get_quote(self, inst, code, fmt):
        return {"type": "success", "result": {"listQuotes": [
            '{"ExchangeInstrumentID": %d, "Touchline": {"LastTradedPrice": 25012.4}}' % inst[0]["exchangeInstrumentID"]]}}


def test_xts_ltp(monkeypatch, tmp_path):
    monkeypatch.setattr(xd, "XTSConnect", FakeXTS)
    monkeypatch.setattr(xd, "_TOKEN_FILE", tmp_path / "tok.json")
    x = xd.XTSData()
    assert x.ltp("NSECM", 26000) == 25012.4
    assert (tmp_path / "tok.json").exists()
    x2 = xd.XTSData()  # second run uses cached token, no login
    assert x2.token == "T"


class FakeNeo:
    def __init__(self, **k):
        self.placed = []

    def totp_login(self, **k):
        return {"data": {"status": "success"}}

    def totp_validate(self, **k):
        return {"data": {"kType": "Trade"}}

    def place_order(self, **k):
        self.placed.append(k)
        return {"stat": "Ok", "nOrdNo": "123"}


@pytest.fixture
def broker(monkeypatch, tmp_path):
    import neo_api_client
    monkeypatch.setattr(neo_api_client, "NeoAPI", FakeNeo)
    monkeypatch.setattr(kbmod, "DATA_DIR", tmp_path)
    kb = KotakBroker(login=False)
    kb._masters["nse_fo"] = pd.DataFrame({
        "pSymbol": [61203, 99999], "pTrdSymbol": ["BANKNIFTY25SEP34500CE", "OTHER"],
        "lLotSize": [35, 75], "pSymbolName": ["BANKNIFTY", "OTHER"]})
    return kb


def test_mapper_by_token(broker):
    m = InstrumentMapper(broker)
    k = m.from_xts("NSEFO", 61203, expect_name="BANKNIFTY")
    assert (k.exchange_segment, k.trading_symbol, k.lot_size) == ("nse_fo", "BANKNIFTY25SEP34500CE", 35)
    with pytest.raises(ValueError):
        InstrumentMapper(broker).from_xts(2, 99999, expect_name="NIFTY")


def test_dry_run_does_not_send(broker, tmp_path):
    r = broker.place_order(OrderRequest("nse_fo", "BANKNIFTY25SEP34500CE", "BUY", 35,
                                        order_type="LIMIT", price=120))
    assert r["dry_run"] and r["payload"]["transaction_type"] == "B" and r["payload"]["order_type"] == "L"
    assert broker.client.placed == []
    assert list(tmp_path.glob("orders_*.csv"))


def test_live_sends_kotak_codes(broker):
    broker.dry_run, broker.logged_in = False, True
    broker.place_order(OrderRequest("nse_fo", "X", "SELL", 35, order_type="SL", price=99, trigger_price=100))
    p = broker.client.placed[0]
    assert (p["transaction_type"], p["order_type"], p["price"], p["trigger_price"]) == ("S", "SL", "99.00", "100.00")


@pytest.mark.parametrize("kw", [
    dict(quantity=5000),                                     # above MAX_ORDER_QTY
    dict(quantity=900, order_type="LIMIT", price=200),       # value 1.8L > 1L
    dict(quantity=35, order_type="LIMIT", price=0),          # limit without price
    dict(quantity=35, order_type="SL-M"),                    # SL-M without trigger
    dict(quantity=35, order_type="MARKET", ref_price=5000),  # market value via LTP
])
def test_risk_blocks(broker, kw):
    base = dict(exchange_segment="nse_fo", trading_symbol="X", side="BUY")
    with pytest.raises(RiskError):
        broker.place_order(OrderRequest(**base, **kw))
