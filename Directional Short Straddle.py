import time
import json
import math
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, time as dtime
from typing import Dict, Optional, Tuple

import pandas as pd
from zoneinfo import ZoneInfo

from helper import get_xtm, get_xtt


# =========================================================
# CONFIG
# =========================================================
class CFG:
    SYMBOL = "NIFTY"

    # True  -> paper trading
    # False -> live trading
    PAPER_TRADE = True

    # Timing (IST)
    ENTRY_TIME = dtime(9, 16, 0)
    EXIT_TIME = dtime(15, 25, 0)
    MARKET_OPEN = dtime(9, 15, 0)
    MARKET_CLOSE = dtime(15, 30, 0)

    # Spot Supertrend
    SPOT_SEGMENT = 1
    SPOT_INSTRUMENT_ID = 26000
    CANDLE_SEC = 300
    ST_PERIOD = 10
    ST_MULTIPLIER = 3.0
    HISTORY_DAYS = 3  # trading days, not calendar days

    # Strike selection
    STRIKE_STEP = 50
    STRIKE_GAP = 200
    OPT_SEGMENT = 2
    OPT_SERIES = "OPTIDX"
    DEFAULT_LOT_SIZE = 65
    LOTS = 1

    # Combined premium target for all days
    TARGET_PCT = 0.10

    # Loop timing
    POLL_SEC = 2.0
    OHLC_RETRY_COUNT = 2
    OHLC_RETRY_SLEEP_SEC = 0.5

    # Live order timing
    LIMIT_WAIT_SEC = 5
    MARKET_WAIT_SEC = 5


IST = ZoneInfo("Asia/Kolkata")
FILLED_STATUS = "Filled"


# =========================================================
# CLIENTS
# =========================================================
xtm, xtm_credentials = get_xtm()
xtt = None
xtt_credentials = None
if not CFG.PAPER_TRADE:
    xtt, xtt_credentials = get_xtt()


# =========================================================
# LOGGER
# =========================================================
def now_ist() -> datetime:
    return datetime.now(IST)


def ts() -> str:
    return now_ist().strftime("%H:%M:%S")


def p(msg: str):
    print(f"[{ts()}] {msg}", flush=True)


# =========================================================
# DATA STRUCTURES
# =========================================================
@dataclass
class Leg:
    option_type: str
    strike: int
    instrument_id: int
    qty: int
    entry_price: float
    entry_app_order_id: Optional[int] = None
    exit_price: Optional[float] = None
    exit_app_order_id: Optional[int] = None


@dataclass
class StraddlePosition:
    trend: str
    expiry: str
    spot_at_entry: float
    atm_at_entry: int
    strike: int
    qty: int
    entry_time: datetime
    ce: Leg
    pe: Leg
    entry_combined: float
    target_combined: float


# =========================================================
# BASIC HELPERS
# =========================================================
def round_to_step(x: float, step: int) -> int:
    return int(round(float(x) / float(step)) * step)


def floor_to_5min(dt: datetime) -> datetime:
    minute = (dt.minute // 5) * 5
    return dt.replace(minute=minute, second=0, microsecond=0)


def last_completed_candle_cutoff(dt: datetime) -> datetime:
    cutoff = floor_to_5min(dt) - timedelta(seconds=1)
    return cutoff.replace(tzinfo=None)


def latest_completed_candle_timestamp(dt: datetime) -> pd.Timestamp:
    return pd.Timestamp(last_completed_candle_cutoff(dt))


def is_weekend(d) -> bool:
    return d.weekday() >= 5


def wait_until_entry():
    while True:
        now = now_ist()

        if now.time() >= CFG.EXIT_TIME:
            raise SystemExit(f"Past exit time {CFG.EXIT_TIME}. Exiting.")

        if now.time() >= CFG.ENTRY_TIME:
            p(f"[INFO] Entry time reached ({CFG.ENTRY_TIME}).")
            return

        remain = int((datetime.combine(now.date(), CFG.ENTRY_TIME, tzinfo=IST) - now).total_seconds())
        p(f"[WAIT] Waiting for entry... (~{max(remain, 0)} sec left)")
        time.sleep(5)


# =========================================================
# SPOT / EXPIRY / OPTION RESOLUTION
# =========================================================
def get_spot_ltp() -> float:
    resp = xtm.get_quote(
        Instruments=[{"exchangeSegment": CFG.SPOT_SEGMENT, "exchangeInstrumentID": CFG.SPOT_INSTRUMENT_ID}],
        xtsMessageCode=1502,
        publishFormat="JSON",
    )
    if resp.get("type") != "success":
        raise RuntimeError(f"get_quote spot failed: {resp}")

    q = json.loads(resp["result"]["listQuotes"][0])
    return float(q["Touchline"]["LastTradedPrice"])


def fetch_nearest_expiry() -> str:
    resp = xtm.get_expiry_date(
        exchangeSegment=CFG.OPT_SEGMENT,
        series=CFG.OPT_SERIES,
        symbol=CFG.SYMBOL,
    )
    raw_list = resp.get("result")
    if not isinstance(raw_list, list) or not raw_list:
        raise RuntimeError(f"Invalid get_expiry_date response: {resp}")

    now = now_ist().replace(tzinfo=None)
    expiries = []
    for item in raw_list:
        try:
            expiries.append(datetime.strptime(str(item).strip(), "%Y-%m-%dT%H:%M:%S"))
        except Exception:
            pass

    future = sorted([x for x in expiries if x >= now])
    if not future:
        raise RuntimeError("No valid future expiry found.")

    return future[0].strftime("%d%b%Y")


def choose_trend_from_row(spot_price: float, supertrend_value: float) -> Optional[str]:
    if pd.isna(spot_price) or pd.isna(supertrend_value):
        return None
    if float(spot_price) > float(supertrend_value):
        return "BULLISH"
    if float(spot_price) < float(supertrend_value):
        return "BEARISH"
    return None


def strike_from_trend(atm_strike: int, trend: str) -> int:
    if trend == "BULLISH":
        return int(atm_strike + CFG.STRIKE_GAP)
    if trend == "BEARISH":
        return int(atm_strike - CFG.STRIKE_GAP)
    raise ValueError(f"Unsupported trend: {trend}")


def get_option_row(strike: int, option_type: str, expiry: str) -> dict:
    resp = xtm.get_option_symbol(
        exchangeSegment=CFG.OPT_SEGMENT,
        series=CFG.OPT_SERIES,
        symbol=CFG.SYMBOL,
        expiryDate=expiry,
        optionType=option_type,
        strikePrice=int(strike),
    )
    if resp.get("type") == "success" and (resp.get("result") or []):
        return resp["result"][0]
    raise RuntimeError(f"get_option_symbol failed for {strike}{option_type} {expiry}: {resp}")


# =========================================================
# SPOT OHLC + SUPERTREND
# =========================================================
def parse_xts_ohlc_response(resp: dict) -> pd.DataFrame:
    if resp.get("type") != "success":
        raise RuntimeError(f"get_ohlc failed: {resp}")

    raw = resp.get("result", {}).get("dataReponse", "")
    if not raw:
        raise RuntimeError(f"Empty dataReponse from get_ohlc: {resp}")

    rows = [r.split("|") for r in raw.split(",") if r.strip()]
    df = pd.DataFrame(rows)

    if len(df.columns) == 7:
        df.columns = ["timestamp", "open", "high", "low", "close", "volume", "oi"]
    elif len(df.columns) == 8:
        df.columns = ["timestamp", "open", "high", "low", "close", "volume", "oi", "unknown"]
    else:
        df = df.iloc[:, :5]
        df.columns = ["timestamp", "open", "high", "low", "close"]

    df["timestamp"] = pd.to_datetime(df["timestamp"].astype(int), unit="s")
    for c in ["open", "high", "low", "close"]:
        df[c] = df[c].astype(float)

    return df.sort_values("timestamp").drop_duplicates(subset=["timestamp"], keep="last").reset_index(drop=True)


def fetch_spot_ohlc_for_day(trade_date, now_dt: datetime) -> pd.DataFrame:
    start_dt = datetime(trade_date.year, trade_date.month, trade_date.day, 9, 15, 0)

    if trade_date == now_dt.date():
        end_dt = datetime(trade_date.year, trade_date.month, trade_date.day, now_dt.hour, now_dt.minute, now_dt.second)
    else:
        end_dt = datetime(trade_date.year, trade_date.month, trade_date.day, 15, 30, 0)

    start_str = start_dt.strftime("%b %d %Y %H%M%S")
    end_str = end_dt.strftime("%b %d %Y %H%M%S")

    last_error = None
    for attempt in range(CFG.OHLC_RETRY_COUNT):
        resp = xtm.get_ohlc(
            exchangeSegment=CFG.SPOT_SEGMENT,
            exchangeInstrumentID=CFG.SPOT_INSTRUMENT_ID,
            startTime=start_str,
            endTime=end_str,
            compressionValue=CFG.CANDLE_SEC,
        )
        try:
            df = parse_xts_ohlc_response(resp)
            df = df[df["timestamp"].dt.date == trade_date].copy()
            df = df[df["timestamp"].dt.time >= CFG.MARKET_OPEN].copy()
            return df.reset_index(drop=True)
        except Exception as e:
            last_error = e
            if attempt < CFG.OHLC_RETRY_COUNT - 1:
                time.sleep(CFG.OHLC_RETRY_SLEEP_SEC)

    raise RuntimeError(str(last_error))


def fetch_multiday_spot_ohlc(now_dt: datetime) -> pd.DataFrame:
    frames = []
    trading_days_collected = 0
    cursor = now_dt.date()

    while trading_days_collected < CFG.HISTORY_DAYS:
        if not is_weekend(cursor):
            try:
                df = fetch_spot_ohlc_for_day(cursor, now_dt)
                if not df.empty:
                    frames.append(df)
                else:
                    p(f"[WARN] Spot OHLC empty for trading day {cursor}")
            except Exception as e:
                p(f"[WARN] Spot OHLC fetch failed for {cursor}: {e}")

            trading_days_collected += 1

        cursor = cursor - timedelta(days=1)

    if not frames:
        raise RuntimeError("No spot OHLC history fetched.")

    out = pd.concat(frames, ignore_index=True)
    out = out.sort_values("timestamp").drop_duplicates(subset=["timestamp"], keep="last").reset_index(drop=True)

    cutoff = last_completed_candle_cutoff(now_dt)
    today_date = now_dt.date()
    out = out[
        (out["timestamp"].dt.date < today_date)
        | ((out["timestamp"].dt.date == today_date) & (out["timestamp"] <= cutoff))
    ].copy().reset_index(drop=True)

    if out.empty:
        raise RuntimeError("No completed spot candles after filtering.")

    return out


def rma(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def calculate_supertrend_on_ohlc(df: pd.DataFrame, period: int, multiplier: float) -> pd.DataFrame:
    data = df.copy().reset_index(drop=True)

    data["prev_close"] = data["close"].shift(1)
    data["tr0"] = data["high"] - data["low"]
    data["tr1"] = (data["high"] - data["prev_close"]).abs()
    data["tr2"] = (data["low"] - data["prev_close"]).abs()
    data["tr"] = data[["tr0", "tr1", "tr2"]].max(axis=1)
    data["atr"] = rma(data["tr"], period)

    hl2 = (data["high"] + data["low"]) / 2.0
    data["basic_upperband"] = hl2 + multiplier * data["atr"]
    data["basic_lowerband"] = hl2 - multiplier * data["atr"]

    final_upperband = [None] * len(data)
    final_lowerband = [None] * len(data)
    supertrend = [None] * len(data)

    for i in range(len(data)):
        if pd.isna(data.loc[i, "atr"]):
            continue

        if i == 0:
            final_upperband[i] = data.loc[i, "basic_upperband"]
            final_lowerband[i] = data.loc[i, "basic_lowerband"]
            continue

        prev_close = data.loc[i - 1, "close"]
        prev_final_upper = final_upperband[i - 1]
        prev_final_lower = final_lowerband[i - 1]
        curr_basic_upper = data.loc[i, "basic_upperband"]
        curr_basic_lower = data.loc[i, "basic_lowerband"]

        if prev_final_upper is None or (curr_basic_upper < prev_final_upper) or (prev_close > prev_final_upper):
            final_upperband[i] = curr_basic_upper
        else:
            final_upperband[i] = prev_final_upper

        if prev_final_lower is None or (curr_basic_lower > prev_final_lower) or (prev_close < prev_final_lower):
            final_lowerband[i] = curr_basic_lower
        else:
            final_lowerband[i] = prev_final_lower

    for i in range(len(data)):
        if i == 0 or pd.isna(data.loc[i, "atr"]):
            continue

        prev_st = supertrend[i - 1]
        curr_close = data.loc[i, "close"]
        curr_fub = final_upperband[i]
        curr_flb = final_lowerband[i]
        prev_fub = final_upperband[i - 1]
        prev_flb = final_lowerband[i - 1]

        if prev_st is None:
            supertrend[i] = curr_fub if curr_close <= curr_fub else curr_flb
        elif prev_st == prev_fub:
            supertrend[i] = curr_fub if curr_close <= curr_fub else curr_flb
        elif prev_st == prev_flb:
            supertrend[i] = curr_flb if curr_close >= curr_flb else curr_fub
        else:
            supertrend[i] = None

    data["final_upperband"] = final_upperband
    data["final_lowerband"] = final_lowerband
    data["supertrend"] = supertrend
    data["trend"] = data.apply(
        lambda r: choose_trend_from_row(r["close"], r["supertrend"]), axis=1
    )
    return data


def get_latest_spot_signal(now_dt: datetime, require_today: bool = True) -> Dict:
    ohlc = fetch_multiday_spot_ohlc(now_dt)
    st_df = calculate_supertrend_on_ohlc(ohlc, CFG.ST_PERIOD, CFG.ST_MULTIPLIER)
    valid = st_df.dropna(subset=["supertrend", "trend"]).copy()

    if valid.empty:
        raise RuntimeError("No valid Supertrend spot rows available.")

    if require_today:
        today_valid = valid[valid["timestamp"].dt.date == now_dt.date()].copy()
        if today_valid.empty:
            raise RuntimeError("No valid Supertrend spot rows for today yet.")
        last = today_valid.iloc[-1]
    else:
        last = valid.iloc[-1]

    return {
        "timestamp": pd.Timestamp(last["timestamp"]),
        "spot": float(last["close"]),
        "supertrend": float(last["supertrend"]),
        "trend": str(last["trend"]),
    }


# =========================================================
# QUOTES / ORDER HELPERS
# =========================================================
def get_bid_ask_ltp(instrument_id: int) -> Dict[str, float]:
    resp = xtm.get_quote(
        Instruments=[{"exchangeSegment": CFG.OPT_SEGMENT, "exchangeInstrumentID": int(instrument_id)}],
        xtsMessageCode=1502,
        publishFormat="JSON",
    )
    if resp.get("type") != "success":
        raise RuntimeError(f"get_quote failed for {instrument_id}: {resp}")

    q = json.loads(resp["result"]["listQuotes"][0])
    tl = q["Touchline"]
    return {
        "bid": float(tl["BidInfo"]["Price"]),
        "ask": float(tl["AskInfo"]["Price"]),
        "ltp": float(tl["LastTradedPrice"]),
    }


def round_price_for_side(price: float, side_const: int) -> float:
    tick = 0.05
    if price is None or price <= 0:
        return price

    scaled = price / tick
    if side_const == xtt.TRANSACTION_TYPE_BUY:
        mult = math.ceil(scaled - 1e-9)
    else:
        mult = math.floor(scaled + 1e-9)
    return float(f"{(mult * tick):.2f}")


def generate_order_uid(prefix: str = "STS") -> str:
    ts_part = int(time.time() * 1_000_000)
    rand_part = random.randint(0, 999_999)
    raw = f"{ts_part}{rand_part:06d}"[-15:]
    return (prefix + raw)[:20]


def side_to_const(side: str) -> int:
    if xtt is None:
        raise RuntimeError("xtt not available in PAPER mode.")
    return xtt.TRANSACTION_TYPE_BUY if side.upper() == "BUY" else xtt.TRANSACTION_TYPE_SELL


def side_to_str(side_const: int) -> str:
    if xtt is None:
        return str(side_const)
    return "BUY" if side_const == xtt.TRANSACTION_TYPE_BUY else "SELL"


def latest_order_state(app_order_id: int) -> Optional[Dict]:
    if xtt is None or xtt_credentials is None:
        raise RuntimeError("Live mode requested but xtt is not initialized.")

    resp = xtt.get_order_history(appOrderID=app_order_id, clientID=xtt_credentials["CLIENT_ID"])
    if resp.get("type") != "success":
        return None

    hist = resp.get("result") or []
    if not hist:
        return None

    o = hist[-1]
    return {
        "status": o.get("OrderStatus"),
        "avg_price": o.get("OrderAverageTradedPrice", "") or o.get("AverageTradedPrice", ""),
    }


def place_limit_live(instrument_id: int, side_const: int, qty: int, raw_price: float, tag: str) -> int:
    if xtt is None or xtt_credentials is None:
        raise RuntimeError("Live mode requested but xtt is not initialized.")

    px = round_price_for_side(raw_price, side_const)
    p(f"  → LIVE LIMIT {side_to_str(side_const)} iid={instrument_id} qty={qty} @ {px:.2f}")

    resp = xtt.place_order(
        exchangeSegment=xtt.EXCHANGE_NSEFO,
        exchangeInstrumentID=int(instrument_id),
        productType=xtt.PRODUCT_MIS,
        orderType=xtt.ORDER_TYPE_LIMIT,
        orderSide=side_const,
        timeInForce=xtt.VALIDITY_DAY,
        disclosedQuantity=0,
        orderQuantity=int(qty),
        limitPrice=float(px),
        stopPrice=0,
        isAMO=False,
        orderUniqueIdentifier=generate_order_uid(tag),
        clientID=xtt_credentials["CLIENT_ID"],
    )
    if resp.get("type") != "success":
        raise RuntimeError(f"place_order failed: {resp}")

    return int(resp["result"]["AppOrderID"])


def modify_to_market(app_order_id: int, qty: int, tag: str) -> bool:
    if xtt is None or xtt_credentials is None:
        raise RuntimeError("Live mode requested but xtt is not initialized.")

    resp = xtt.modify_order(
        appOrderID=app_order_id,
        modifiedProductType=xtt.PRODUCT_MIS,
        modifiedOrderType=xtt.ORDER_TYPE_MARKET,
        modifiedOrderQuantity=int(qty),
        modifiedDisclosedQuantity=0,
        modifiedLimitPrice=0,
        modifiedStopPrice=0,
        modifiedTimeInForce=xtt.VALIDITY_DAY,
        orderUniqueIdentifier=generate_order_uid(tag),
        clientID=xtt_credentials["CLIENT_ID"],
    )
    return resp.get("type") == "success"


def simulate_fill_paper(instrument_id: int, side: str, qty: int) -> float:
    q = get_bid_ask_ltp(instrument_id)
    if side.upper() == "SELL":
        fill = q["bid"] if q["bid"] > 0 else q["ltp"]
    else:
        fill = q["ask"] if q["ask"] > 0 else q["ltp"]
    p(f"  → PAPER {side.upper()} iid={instrument_id} qty={qty} @ {fill:.2f}")
    return float(fill)


def place_and_fill(instrument_id: int, side: str, qty: int, tag: str) -> Tuple[Optional[int], float]:
    side = side.upper()

    if CFG.PAPER_TRADE:
        return None, simulate_fill_paper(instrument_id, side, qty)

    if xtt is None:
        raise RuntimeError("xtt client not initialized (live mode expected).")

    side_const = side_to_const(side)
    q = get_bid_ask_ltp(instrument_id)
    raw_price = q["bid"] if side == "SELL" else q["ask"]
    if raw_price <= 0:
        raw_price = q["ltp"]

    app_id = place_limit_live(instrument_id, side_const, qty, raw_price, tag=tag)
    time.sleep(CFG.LIMIT_WAIT_SEC)

    st = latest_order_state(app_id)
    if st and st["status"] == FILLED_STATUS and st["avg_price"] not in ("", None):
        fill = float(st["avg_price"])
        p(f"  ✅ LIVE FILLED LIMIT {side} @ {fill:.2f}")
        return app_id, fill

    p("  ⚠️ LIMIT not filled -> MARKET convert")
    ok = modify_to_market(app_id, qty, tag=tag)
    if not ok:
        raise RuntimeError(f"MARKET modify failed for AppOrderID={app_id}")

    time.sleep(CFG.MARKET_WAIT_SEC)
    st = latest_order_state(app_id)
    if st and st["status"] == FILLED_STATUS and st["avg_price"] not in ("", None):
        fill = float(st["avg_price"])
        p(f"  ✅ LIVE FILLED MARKET {side} @ {fill:.2f}")
        return app_id, fill

    raise RuntimeError(f"Order still not filled. AppOrderID={app_id}, state={st}")


# =========================================================
# STRADDLE LOGIC
# =========================================================
def get_combined_live_premium(pos: StraddlePosition) -> Tuple[float, float, float]:
    ce_q = get_bid_ask_ltp(pos.ce.instrument_id)
    pe_q = get_bid_ask_ltp(pos.pe.instrument_id)
    ce_ltp = ce_q["ltp"]
    pe_ltp = pe_q["ltp"]
    return ce_ltp + pe_ltp, ce_ltp, pe_ltp


def enter_straddle(signal: Dict) -> StraddlePosition:
    expiry = fetch_nearest_expiry()
    atm = round_to_step(signal["spot"], CFG.STRIKE_STEP)
    strike = strike_from_trend(atm, signal["trend"])

    ce_row = get_option_row(strike, "CE", expiry)
    pe_row = get_option_row(strike, "PE", expiry)

    lot_size = int(ce_row.get("LotSize") or pe_row.get("LotSize") or CFG.DEFAULT_LOT_SIZE)
    qty = lot_size * CFG.LOTS

    p(
        f"[ENTRY_SETUP] signal_ts={signal['timestamp']} | trend={signal['trend']} | spot={signal['spot']:.2f} | "
        f"st={signal['supertrend']:.2f} | ATM={atm} | strike={strike} | expiry={expiry} | qty={qty}"
    )

    ce_app_id, ce_entry = place_and_fill(int(ce_row["ExchangeInstrumentID"]), "SELL", qty, tag="STSCE")
    pe_app_id, pe_entry = place_and_fill(int(pe_row["ExchangeInstrumentID"]), "SELL", qty, tag="STSPE")

    entry_combined = float(ce_entry + pe_entry)
    target_combined = entry_combined * (1.0 - CFG.TARGET_PCT)

    pos = StraddlePosition(
        trend=signal["trend"],
        expiry=expiry,
        spot_at_entry=float(signal["spot"]),
        atm_at_entry=int(atm),
        strike=int(strike),
        qty=int(qty),
        entry_time=now_ist(),
        ce=Leg("CE", int(strike), int(ce_row["ExchangeInstrumentID"]), int(qty), float(ce_entry), ce_app_id),
        pe=Leg("PE", int(strike), int(pe_row["ExchangeInstrumentID"]), int(qty), float(pe_entry), pe_app_id),
        entry_combined=entry_combined,
        target_combined=target_combined,
    )

    p(
        f"[ENTRY] SHORT STRADDLE strike={pos.strike} | CE={pos.ce.entry_price:.2f} | PE={pos.pe.entry_price:.2f} | "
        f"combined={pos.entry_combined:.2f} | target={pos.target_combined:.2f}"
    )
    return pos


def exit_straddle(pos: StraddlePosition, reason: str) -> Dict:
    p(f"[EXIT] reason={reason} | strike={pos.strike}")

    ce_exit_id, ce_exit = place_and_fill(pos.ce.instrument_id, "BUY", pos.ce.qty, tag="XCE")
    pe_exit_id, pe_exit = place_and_fill(pos.pe.instrument_id, "BUY", pos.pe.qty, tag="XPE")

    pos.ce.exit_app_order_id = ce_exit_id
    pos.pe.exit_app_order_id = pe_exit_id
    pos.ce.exit_price = ce_exit
    pos.pe.exit_price = pe_exit

    ce_pnl = pos.ce.entry_price - ce_exit
    pe_pnl = pos.pe.entry_price - pe_exit
    total_points = ce_pnl + pe_pnl
    total_rupees = total_points * pos.qty

    summary = {
        "reason": reason,
        "trend": pos.trend,
        "expiry": pos.expiry,
        "strike": pos.strike,
        "entry_combined": pos.entry_combined,
        "exit_combined": ce_exit + pe_exit,
        "ce_entry": pos.ce.entry_price,
        "ce_exit": ce_exit,
        "pe_entry": pos.pe.entry_price,
        "pe_exit": pe_exit,
        "total_points": total_points,
        "total_rupees": total_rupees,
    }

    p(
        f"[EXIT_DONE] CE {pos.ce.entry_price:.2f}->{ce_exit:.2f} | PE {pos.pe.entry_price:.2f}->{pe_exit:.2f} | "
        f"points={total_points:.2f} | rupees={total_rupees:.2f}"
    )
    return summary


# =========================================================
# MAIN ENGINE
# =========================================================
class SpotSupertrendShortStraddleBot:
    def __init__(self):
        self.position: Optional[StraddlePosition] = None
        self.last_signal_ts: Optional[pd.Timestamp] = None
        self.last_signal: Optional[Dict] = None
        self.next_st_check_after: Optional[pd.Timestamp] = None
        self.trade_log = []

    def bootstrap_signal(self):
        p("[BOOT] Waiting for first valid completed Supertrend candle for today...")
        while True:
            now_dt = now_ist()

            if now_dt.time() >= CFG.EXIT_TIME:
                raise SystemExit(f"Past exit time {CFG.EXIT_TIME}. Exiting.")

            try:
                sig = get_latest_spot_signal(now_dt, require_today=True)
                self.last_signal = sig
                self.last_signal_ts = sig["timestamp"]
                self.next_st_check_after = sig["timestamp"]
                p(
                    f"[SIGNAL] ts={sig['timestamp']} | spot={sig['spot']:.2f} | supertrend={sig['supertrend']:.2f} | "
                    f"trend={sig['trend']}"
                )
                return sig
            except Exception as e:
                p(f"[WAIT] Bootstrap signal not ready yet: {e}")
                time.sleep(CFG.POLL_SEC)

    def run(self):
        wait_until_entry()
        first_signal = self.bootstrap_signal()
        self.position = enter_straddle(first_signal)

        while True:
            now_dt = now_ist()

            if now_dt.time() >= CFG.EXIT_TIME:
                p("[INFO] Exit time reached.")
                if self.position is not None:
                    self.trade_log.append(exit_straddle(self.position, reason="TIME_EXIT"))
                    self.position = None
                break

            if self.position is not None:
                combined, ce_ltp, pe_ltp = get_combined_live_premium(self.position)
                mtm_points = self.position.entry_combined - combined
                mtm_rupees = mtm_points * self.position.qty
                p(
                    f"[MTM] strike={self.position.strike} | combined={combined:.2f} | target={self.position.target_combined:.2f} | "
                    f"ce={ce_ltp:.2f} | pe={pe_ltp:.2f} | mtm_points={mtm_points:.2f} | mtm_rupees={mtm_rupees:.2f}"
                )

                if combined <= self.position.target_combined:
                    p(f"[TARGET] Hit at combined premium={combined:.2f}")
                    self.trade_log.append(exit_straddle(self.position, reason="TARGET_HIT"))
                    self.position = None
                    break

            current_completed_ts = latest_completed_candle_timestamp(now_dt)
            if self.next_st_check_after is not None and current_completed_ts <= self.next_st_check_after:
                time.sleep(CFG.POLL_SEC)
                continue

            try:
                sig = get_latest_spot_signal(now_dt, require_today=True)
                self.last_signal = sig
            except Exception as e:
                p(f"[WARN] Signal fetch failed: {e}")
                time.sleep(CFG.POLL_SEC)
                continue

            self.next_st_check_after = sig["timestamp"]

            if self.last_signal_ts is None or sig["timestamp"] > self.last_signal_ts:
                self.last_signal_ts = sig["timestamp"]
                p(
                    f"[NEW_CANDLE] ts={sig['timestamp']} | spot={sig['spot']:.2f} | supertrend={sig['supertrend']:.2f} | trend={sig['trend']}"
                )

                if self.position is None:
                    self.position = enter_straddle(sig)
                elif sig["trend"] != self.position.trend:
                    p(f"[REVERSAL] {self.position.trend} -> {sig['trend']}")
                    self.trade_log.append(exit_straddle(self.position, reason="SUPERTREND_REVERSAL"))
                    self.position = enter_straddle(sig)

            time.sleep(CFG.POLL_SEC)

        p("[DONE] Bot finished.")
        if self.trade_log:
            df = pd.DataFrame(self.trade_log)
            p("[SUMMARY]\n" + df.to_string(index=False))


if __name__ == "__main__":
    SpotSupertrendShortStraddleBot().run()