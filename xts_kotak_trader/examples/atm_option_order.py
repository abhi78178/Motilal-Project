"""End-to-end example: data from XTS, order through Kotak Neo.

1. NIFTY spot from XTS
2. nearest weekly expiry and ATM strike
3. ATM CE (or PE) instrument and its LTP from XTS
4. map to Kotak trading symbol, place 1 lot as a LIMIT order a little above LTP

With DRY_RUN=true (default) the order is only logged.

  python examples/atm_option_order.py --underlying NIFTY --type CE --lots 1
"""
import _bootstrap  # noqa: F401

import argparse
from datetime import datetime

from core.instrument_map import InstrumentMapper
from core.kotak_broker import KotakBroker, OrderRequest
from core.xts_data import INDEX_IDS, XTSData

STRIKE_STEP = {"NIFTY": 50, "BANKNIFTY": 100, "FINNIFTY": 50, "MIDCPNIFTY": 25}


def to_xts_expiry(raw: str) -> str:
    """'2026-12-15T14:30:00' -> '15Dec2026' (format get_option_symbol wants)."""
    return datetime.fromisoformat(raw[:19]).strftime("%d%b%Y")


def round_tick(px: float, tick: float = 0.05) -> float:
    return round(round(px / tick) * tick, 2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--underlying", default="NIFTY", choices=list(STRIKE_STEP))
    ap.add_argument("--type", default="CE", choices=["CE", "PE"])
    ap.add_argument("--side", default="BUY", choices=["BUY", "SELL"])
    ap.add_argument("--lots", type=int, default=1)
    ap.add_argument("--slippage", type=float, default=0.5, help="% above/below LTP for the limit")
    a = ap.parse_args()

    xts = XTSData()
    spot = xts.ltp("NSECM", INDEX_IDS[a.underlying])
    step = STRIKE_STEP[a.underlying]
    atm = round(spot / step) * step

    expiries = sorted(xts.expiries(a.underlying), key=lambda s: s[:19])
    expiry = to_xts_expiry(expiries[0])

    opt = xts.option_instrument(a.underlying, expiry, a.type, atm)
    opt_id = opt["ExchangeInstrumentID"]
    ltp = xts.ltp("NSEFO", opt_id)
    print(f"{a.underlying} spot {spot:,.2f} | ATM {atm} {a.type} {expiry} | XTS id {opt_id} | LTP {ltp:,.2f}")

    kb = KotakBroker()
    k = InstrumentMapper(kb).from_xts_instrument(opt)
    adj = 1 + a.slippage / 100 if a.side == "BUY" else 1 - a.slippage / 100
    limit = round_tick(ltp * adj)

    order = OrderRequest(
        exchange_segment=k.exchange_segment, trading_symbol=k.trading_symbol,
        side=a.side, quantity=a.lots * k.lot_size, product="MIS",
        order_type="LIMIT", price=limit, tag="atm_example",
    )
    print(f"{'DRY RUN' if kb.dry_run else 'LIVE'}: {a.side} {order.quantity} {k.trading_symbol} @ {limit:,.2f}")
    print(kb.place_order(order))


if __name__ == "__main__":
    main()
