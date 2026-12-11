"""XTS market-data wrapper: login (token cached for the day), quotes, LTP,
OHLC candles as DataFrames, option/future lookup and the instrument master."""
from __future__ import annotations

import json
from datetime import date, datetime
from typing import Iterable

import pandas as pd

from xts_sdk import XTSConnect

from .log import get_logger
from .settings import DATA_DIR, SESSION_DIR, XTS, require

log = get_logger("xts")

# XTS exchange segment codes
SEG = {"NSECM": 1, "NSEFO": 2, "NSECD": 3, "BSECM": 11, "BSEFO": 12, "MCXFO": 51}
SEG_NAME = {v: k for k, v in SEG.items()}

# Common index instrument IDs on NSECM (segment 1)
INDEX_IDS = {"NIFTY": 26000, "BANKNIFTY": 26001, "FINNIFTY": 26034, "MIDCPNIFTY": 26121}

# XTS message codes
MSG_TOUCHLINE, MSG_DEPTH, MSG_OI, MSG_LTP = 1501, 1502, 1510, 1512


_TOKEN_FILE = SESSION_DIR / "xts_market_token.json"


def _seg(segment) -> int:
    return segment if isinstance(segment, int) else SEG[str(segment).upper()]


class XTSData:
    def __init__(self, force_login: bool = False):
        require(XTS, "root_url", "api_key", "api_secret")
        self.client = XTSConnect(
            XTS.api_key, XTS.api_secret, XTS.source,
            root=XTS.root_url, disable_ssl=XTS.disable_ssl,
        )
        self.token, self.user_id = self._login(force_login)
        self.client._set_common_variables(self.token, self.user_id, False)

    # ------------------------------------------------------------------ auth
    def _login(self, force: bool) -> tuple[str, str]:
        if not force and _TOKEN_FILE.exists():
            cached = json.loads(_TOKEN_FILE.read_text())
            if cached.get("date") == date.today().isoformat():
                log.info("Using cached XTS market-data token for today")
                return cached["token"], cached.get("userID") or XTS.user_id
        resp = self.client.marketdata_login()
        if not isinstance(resp, dict) or resp.get("type") != "success":
            raise RuntimeError(f"XTS market-data login failed: {resp}")
        token = resp["result"]["token"]
        user_id = resp["result"].get("userID") or XTS.user_id
        _TOKEN_FILE.write_text(json.dumps(
            {"date": date.today().isoformat(), "token": token, "userID": user_id}))
        log.info("XTS market-data login OK (user %s)", user_id)
        return token, user_id

    def _call(self, fn, *args, retry_login: bool = True, **kwargs):
        """Call an SDK method; on token expiry, log in again once and retry."""
        from xts_sdk.Exception import XTSTokenException
        try:
            resp = fn(*args, **kwargs)
        except XTSTokenException:
            if not retry_login:
                raise
            log.warning("XTS token rejected, logging in again")
            self.token, self.user_id = self._login(force=True)
            self.client._set_common_variables(self.token, self.user_id, False)
            resp = fn(*args, **kwargs)
        if not isinstance(resp, dict) or resp.get("type") != "success":
            raise RuntimeError(f"XTS {fn.__name__} failed: {resp}")
        return resp["result"]

    # ---------------------------------------------------------------- quotes
    def quote(self, instruments: Iterable[tuple], code: int = MSG_TOUCHLINE) -> list[dict]:
        """instruments: [(segment, instrument_id), ...]; segment may be 'NSEFO' or 2."""
        inst = [{"exchangeSegment": _seg(s), "exchangeInstrumentID": int(i)} for s, i in instruments]
        result = self._call(self.client.get_quote, inst, code, "JSON")
        return [json.loads(q) if isinstance(q, str) else q for q in result.get("listQuotes", [])]

    def ltp(self, segment, instrument_id: int) -> float:
        q = self.quote([(segment, instrument_id)], MSG_TOUCHLINE)
        if not q:
            raise RuntimeError(f"No quote for {segment}:{instrument_id}")
        t = q[0].get("Touchline", q[0])
        return float(t["LastTradedPrice"])

    def ltps(self, instruments: Iterable[tuple]) -> dict[int, float]:
        out = {}
        for q in self.quote(instruments, MSG_TOUCHLINE):
            t = q.get("Touchline", q)
            out[int(q["ExchangeInstrumentID"])] = float(t["LastTradedPrice"])
        return out

    # ------------------------------------------------------------------ OHLC
    def ohlc(self, segment, instrument_id: int, start: datetime, end: datetime,
             interval_sec: int = 60) -> pd.DataFrame:
        """Historical candles. interval_sec: 60, 180, 300, 900, 1800, 3600, 86400 ..."""
        result = self._call(
            self.client.get_ohlc,
            exchangeSegment=SEG_NAME.get(_seg(segment), segment),
            exchangeInstrumentID=int(instrument_id),
            startTime=start.strftime("%b %d %Y %H%M%S"),
            endTime=end.strftime("%b %d %Y %H%M%S"),
            compressionValue=interval_sec,
        )
        raw = result.get("dataReponse") or result.get("dataResponse") or ""
        return parse_ohlc(raw)

    # --------------------------------------------------- instrument lookups
    def option_instrument(self, symbol: str, expiry: str, opt_type: str, strike: float,
                          series: str = "OPTIDX", segment="NSEFO") -> dict:
        """expiry like '16Dec2025' (XTS format). Returns the XTS instrument dict."""
        res = self._call(self.client.get_option_symbol, exchangeSegment=_seg(segment),
                         series=series, symbol=symbol, expiryDate=expiry,
                         optionType=opt_type.upper(), strikePrice=int(strike))
        if not res:
            raise RuntimeError(f"No option found {symbol} {expiry} {strike}{opt_type}")
        return res[0]

    def future_instrument(self, symbol: str, expiry: str, series: str = "FUTIDX",
                          segment="NSEFO") -> dict:
        res = self._call(self.client.get_future_symbol, exchangeSegment=_seg(segment),
                         series=series, symbol=symbol, expiryDate=expiry)
        if not res:
            raise RuntimeError(f"No future found {symbol} {expiry}")
        return res[0]

    def expiries(self, symbol: str, series: str = "OPTIDX", segment="NSEFO") -> list[str]:
        return self._call(self.client.get_expiry_date, exchangeSegment=_seg(segment),
                          series=series, symbol=symbol)

    def equity_instrument(self, symbol: str, series: str = "EQ", segment="NSECM") -> dict:
        res = self._call(self.client.get_equity_symbol, exchangeSegment=_seg(segment),
                         series=series, symbol=symbol)
        if not res:
            raise RuntimeError(f"No equity found {symbol}")
        return res[0]

    def master(self, segments=("NSECM", "NSEFO"), save: bool = True) -> pd.DataFrame:
        """Download the instrument master into a DataFrame (and data/xts_master.csv)."""
        result = self._call(self.client.get_master, [SEG_NAME.get(_seg(s), s) for s in segments])
        df = parse_master(result if isinstance(result, str) else result.get("result", ""))
        if save:
            df.to_csv(DATA_DIR / "xts_master.csv", index=False)
            log.info("Saved %d instruments to data/xts_master.csv", len(df))
        return df

    # ------------------------------------------------------------- streaming
    def subscribe(self, instruments: Iterable[tuple], code: int = MSG_TOUCHLINE):
        inst = [{"exchangeSegment": _seg(s), "exchangeInstrumentID": int(i)} for s, i in instruments]
        return self._call(self.client.send_subscription, inst, code)

    def unsubscribe(self, instruments: Iterable[tuple], code: int = MSG_TOUCHLINE):
        inst = [{"exchangeSegment": _seg(s), "exchangeInstrumentID": int(i)} for s, i in instruments]
        return self._call(self.client.send_unsubscription, inst, code)


# ------------------------------------------------------------------ parsers
def parse_ohlc(raw: str) -> pd.DataFrame:
    """XTS returns 'epoch|o|h|l|c|vol|oi|,epoch|...'. Timestamps are IST
    wall-clock encoded as epoch, so they are converted without a tz shift."""
    rows = []
    for rec in raw.split(","):
        parts = rec.strip().split("|")
        if len(parts) < 5 or not parts[0]:
            continue
        vol = float(parts[5]) if len(parts) > 5 and parts[5] else 0.0
        oi = float(parts[6]) if len(parts) > 6 and parts[6] else 0.0
        rows.append([int(parts[0]), *map(float, parts[1:5]), vol, oi])
    df = pd.DataFrame(rows, columns=["epoch", "open", "high", "low", "close", "volume", "oi"])
    df.insert(0, "timestamp", pd.to_datetime(df["epoch"], unit="s"))
    return df.drop(columns="epoch")


_OPT_TYPE = {"3": "CE", "4": "PE"}


def parse_master(raw: str) -> pd.DataFrame:
    """Pipe-delimited XTS master. Row layouts differ:
    - options (23 fields): ...|UnderlyingIndexName|Expiry|Strike|OptType(3=CE,4=PE)|DisplayName|...
    - futures (21 fields): ...|UnderlyingIndexName|Expiry|DisplayName|...   (no strike/type)
    - cash    (22 fields): ...|Multiplier|Name|ISIN|...|DisplayName|...
    Returns one tidy frame with the fields a strategy needs."""
    rows = []
    for line in raw.splitlines():
        p = line.strip().split("|")
        if len(p) < 14:
            continue
        row = {
            "ExchangeSegment": p[0], "ExchangeInstrumentID": p[1], "Name": p[3],
            "Description": p[4], "Series": p[5], "TickSize": p[11], "LotSize": p[12],
            "FreezeQty": p[10], "Expiry": None, "Strike": None, "OptionType": None,
            "DisplayName": None,
        }
        if p[0].endswith("FO") or p[0].endswith("CD"):
            row["Expiry"] = p[16] if len(p) > 16 else None
            if len(p) >= 23:
                row["Strike"], row["OptionType"] = p[17], _OPT_TYPE.get(p[18], p[18])
                row["DisplayName"] = p[19]
            elif len(p) > 17:
                row["OptionType"], row["DisplayName"] = "FUT", p[17]
        else:
            row["DisplayName"] = p[18] if len(p) > 18 else p[4]
        rows.append(row)
    df = pd.DataFrame(rows)
    for c in ("ExchangeInstrumentID", "LotSize", "FreezeQty", "TickSize", "Strike"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["Expiry"] = pd.to_datetime(df["Expiry"], errors="coerce")
    return df
