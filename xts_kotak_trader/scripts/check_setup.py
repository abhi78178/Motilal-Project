"""Run this first. Checks .env, logs in to XTS (fetches NIFTY LTP) and to
Kotak Neo (shows limits). Places no orders."""
import _bootstrap  # noqa: F401

from core.settings import KOTAK, RISK, XTS
from core.xts_data import INDEX_IDS, XTSData


def main():
    print(f"DRY_RUN = {RISK.dry_run}  |  MAX_ORDER_QTY = {RISK.max_order_qty:g}  |  "
          f"MAX_ORDER_VALUE = ₹{RISK.max_order_value:,.2f}")

    print("\n[1/2] XTS market data ...")
    xts = XTSData()
    print(f"  NIFTY LTP: {xts.ltp('NSECM', INDEX_IDS['NIFTY']):,.2f}")

    print("\n[2/2] Kotak Neo ...")
    if not KOTAK.consumer_key:
        print("  KOTAK_CONSUMER_KEY not set - skipped")
        return
    from core.kotak_broker import KotakBroker
    kb = KotakBroker()
    print("  Limits:", kb.limits())
    print("\nAll good.")


if __name__ == "__main__":
    main()
