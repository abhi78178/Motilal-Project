from datetime import datetime
from zoneinfo import ZoneInfo
from helper import get_xtm

xtm, _ = get_xtm();
IST = ZoneInfo("Asia/Kolkata")


def _nearest_any(symbol, series, seg):
    def parse_ist(s):
        s = s.replace('Z', '+00:00')
        dt = datetime.fromisoformat(s)
        return (dt.replace(tzinfo=IST) if dt.tzinfo is None else dt.astimezone(IST))

    ds = sorted(parse_ist(s) for s in xtm.get_expiry_date(exchangeSegment=seg, series=series, symbol=symbol)['result'])
    now = datetime.now(IST)
    today = now.date()

    # Find first expiry >= now
    nxt = next((d for d in ds if d >= now), None)

    # If nearest expiry is today, get the next one
    if nxt and nxt.date() == today:
        nxt = next((d for d in ds if d > nxt), None)

    return nxt


def _nearest_0dte(symbol, series, seg):
    def parse_ist(s):
        s = s.replace('Z', '+00:00')
        dt = datetime.fromisoformat(s)
        return (dt.replace(tzinfo=IST) if dt.tzinfo is None else dt.astimezone(IST))

    ds = sorted(parse_ist(s) for s in xtm.get_expiry_date(exchangeSegment=seg, series=series, symbol=symbol)['result'])
    now = datetime.now(IST)
    today = now.date()

    # Find expiry that matches today's date
    today_expiry = next((d for d in ds if d.date() == today), None)

    return today_expiry


# Existing functions (unchanged)
nifty_expiry = lambda: _nearest_any('NIFTY', 'OPTIDX', 2)
sensex_expiry = lambda: _nearest_any('SENSEX', 'IO', 12)

# New 0DTE functions
nifty_expiry_0dte = lambda: _nearest_0dte('NIFTY', 'OPTIDX', 2)
sensex_expiry_0dte = lambda: _nearest_0dte('SENSEX', 'IO', 12)