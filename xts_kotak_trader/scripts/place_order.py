"""Place an order on Kotak Neo. Asks for confirmation unless --yes.
Respects DRY_RUN in .env (default true: nothing is sent).

Identify the contract either by its XTS id (mapped to Kotak automatically)
or directly by Kotak trading symbol:

  python scripts/place_order.py --xts-seg NSEFO --xts-id 61203 --side BUY --lots 1
  python scripts/place_order.py --kotak-seg nse_cm --symbol SBIN-EQ --side BUY --qty 1 \
      --type LIMIT --price 780 --product CNC
"""
import _bootstrap  # noqa: F401

import argparse

from core.instrument_map import InstrumentMapper
from core.kotak_broker import KotakBroker, OrderRequest


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--xts-seg")
    ap.add_argument("--xts-id", type=int)
    ap.add_argument("--kotak-seg")
    ap.add_argument("--symbol", help="Kotak trading symbol (pTrdSymbol)")
    ap.add_argument("--side", required=True, choices=["BUY", "SELL"])
    q = ap.add_mutually_exclusive_group(required=True)
    q.add_argument("--lots", type=int)
    q.add_argument("--qty", type=int, help="units, not lots")
    ap.add_argument("--type", default="MARKET", choices=["MARKET", "LIMIT", "SL", "SL-M"])
    ap.add_argument("--price", type=float, default=0)
    ap.add_argument("--trigger", type=float, default=0)
    ap.add_argument("--product", default="MIS", choices=["MIS", "NRML", "CNC", "MTF"])
    ap.add_argument("--validity", default="DAY", choices=["DAY", "IOC"])
    ap.add_argument("--yes", action="store_true", help="skip confirmation")
    a = ap.parse_args()

    kb = KotakBroker()
    ref_price = None
    if a.xts_seg and a.xts_id:
        inst = InstrumentMapper(kb).from_xts(a.xts_seg, a.xts_id)
        seg, sym, lot = inst.exchange_segment, inst.trading_symbol, inst.lot_size
        try:  # LTP for the order-value risk check on market orders
            from core.xts_data import XTSData
            ref_price = XTSData().ltp(a.xts_seg, a.xts_id)
        except Exception as e:
            print("Could not fetch LTP from XTS:", e)
    elif a.kotak_seg and a.symbol:
        row = kb.lookup_symbol(a.kotak_seg, a.symbol)
        seg, sym = a.kotak_seg, a.symbol
        lot = int(float({k.lower(): v for k, v in row.items()}.get("llotsize", 1) or 1))
    else:
        ap.error("give --xts-seg/--xts-id or --kotak-seg/--symbol")

    qty = a.qty if a.qty else a.lots * lot
    if a.lots is None and seg.endswith("_fo") and qty % lot:
        ap.error(f"Quantity {qty} is not a multiple of lot size {lot}")

    o = OrderRequest(exchange_segment=seg, trading_symbol=sym, side=a.side, quantity=qty,
                     product=a.product, order_type=a.type, price=a.price,
                     trigger_price=a.trigger, validity=a.validity, ref_price=ref_price)
    mode = "DRY RUN" if kb.dry_run else "LIVE"
    print(f"\n[{mode}] {a.side} {qty} x {sym} ({seg}) {a.type}"
          f"{' @ ' + format(a.price, ',.2f') if a.price else ''} {a.product}"
          f"{'  (LTP ' + format(ref_price, ',.2f') + ')' if ref_price else ''}")
    if not a.yes and input("Confirm? [y/N] ").strip().lower() != "y":
        print("Cancelled.")
        return
    print(kb.place_order(o))


if __name__ == "__main__":
    main()
