"""Stream live LTP ticks from XTS.

  python scripts/stream_ltp.py --seg NSECM --id 26000 --id 26001
"""
import _bootstrap  # noqa: F401

import argparse
from datetime import datetime

from core.xts_data import MSG_TOUCHLINE, XTSData
from core.xts_stream import XTSStream


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seg", default="NSECM")
    ap.add_argument("--id", action="append", type=int, required=True)
    a = ap.parse_args()

    xts = XTSData()
    insts = [(a.seg, i) for i in a.id]

    def on_tick(inst_id, ltp, msg):
        print(f"{datetime.now():%H:%M:%S}  {inst_id:>10}  {ltp:>12,.2f}")

    stream = XTSStream(xts.token, xts.user_id, on_tick)
    stream.on("connect", lambda: xts.subscribe(insts, MSG_TOUCHLINE))
    try:
        stream.start()
    except KeyboardInterrupt:
        xts.unsubscribe(insts, MSG_TOUCHLINE)
        stream.disconnect()


if __name__ == "__main__":
    main()
