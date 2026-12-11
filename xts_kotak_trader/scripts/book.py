"""Show Kotak Neo order book, trades, positions, holdings or limits.

  python scripts/book.py orders | trades | positions | holdings | limits
  python scripts/book.py cancel --order-id 250101000012345
"""
import _bootstrap  # noqa: F401

import argparse

import pandas as pd

from core.kotak_broker import KotakBroker

pd.set_option("display.width", 200)
pd.set_option("display.max_columns", 30)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["orders", "trades", "positions", "holdings", "limits", "cancel"])
    ap.add_argument("--order-id")
    a = ap.parse_args()
    kb = KotakBroker()
    if a.what == "orders":
        print(kb.order_book())
    elif a.what == "trades":
        print(kb.trade_book())
    elif a.what == "positions":
        print(kb.positions())
    elif a.what == "holdings":
        print(kb.holdings())
    elif a.what == "limits":
        print(kb.limits())
    elif a.what == "cancel":
        if not a.order_id:
            ap.error("--order-id required")
        print(kb.cancel_order(a.order_id))


if __name__ == "__main__":
    main()
