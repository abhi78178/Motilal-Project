"""Fetch market data from XTS.

Examples
  python scripts/fetch_data.py ltp --seg NSECM --id 26000              # NIFTY spot
  python scripts/fetch_data.py ltp --seg NSEFO --id 61203 --id 61204   # several
  python scripts/fetch_data.py ohlc --seg NSECM --id 26000 --days 5 --interval 300
  python scripts/fetch_data.py option --symbol NIFTY --expiry 30Dec2026 --strike 26000 --type CE
  python scripts/fetch_data.py expiries --symbol NIFTY
  python scripts/fetch_data.py master --seg NSECM --seg NSEFO
"""
import _bootstrap  # noqa: F401

import argparse
from datetime import datetime, timedelta

from core.settings import DATA_DIR
from core.xts_data import XTSData


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["ltp", "quote", "ohlc", "option", "expiries", "master"])
    ap.add_argument("--seg", action="append", help="NSECM, NSEFO, BSECM, BSEFO, MCXFO")
    ap.add_argument("--id", action="append", type=int, help="XTS ExchangeInstrumentID")
    ap.add_argument("--days", type=int, default=1)
    ap.add_argument("--interval", type=int, default=60, help="seconds per candle")
    ap.add_argument("--symbol")
    ap.add_argument("--expiry", help="XTS format, e.g. 30Dec2026")
    ap.add_argument("--strike", type=float)
    ap.add_argument("--type", default="CE")
    ap.add_argument("--series", default="OPTIDX")
    a = ap.parse_args()

    xts = XTSData()
    seg = (a.seg or ["NSECM"])[0]

    if a.what == "ltp":
        print(xts.ltps([(seg, i) for i in a.id]))
    elif a.what == "quote":
        for q in xts.quote([(seg, i) for i in a.id]):
            print(q)
    elif a.what == "ohlc":
        end = datetime.now()
        start = (end - timedelta(days=a.days)).replace(hour=9, minute=15, second=0)
        df = xts.ohlc(seg, a.id[0], start, end, a.interval)
        out = DATA_DIR / f"ohlc_{seg}_{a.id[0]}_{a.interval}s_{end:%Y%m%d}.csv"
        df.to_csv(out, index=False)
        print(df.tail(10).to_string(index=False))
        print(f"\n{len(df)} candles saved to {out}")
    elif a.what == "option":
        inst = xts.option_instrument(a.symbol, a.expiry, a.type, a.strike, series=a.series)
        print({k: inst.get(k) for k in ("ExchangeInstrumentID", "DisplayName", "LotSize", "Description")})
        print("LTP:", xts.ltp("NSEFO", inst["ExchangeInstrumentID"]))
    elif a.what == "expiries":
        print(xts.expiries(a.symbol, series=a.series))
    elif a.what == "master":
        df = xts.master(a.seg or ["NSECM", "NSEFO"])
        print(df.head().to_string())


if __name__ == "__main__":
    main()
