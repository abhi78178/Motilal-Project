"""Kotak Neo order placement (kotakneoapi 3.x, TOTP + MPIN login).

Every order passes through `_risk_check` and, when DRY_RUN=true, is logged
but never sent. Orders are also written to data/orders_YYYY-MM-DD.csv."""
from __future__ import annotations

import csv
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from getpass import getpass

import httpx
import pandas as pd
import pyotp

from .log import get_logger
from .settings import DATA_DIR, KOTAK, RISK, require

log = get_logger("kotak")

# Friendly names -> Kotak codes
ORDER_TYPE = {"MARKET": "MKT", "MKT": "MKT", "LIMIT": "L", "L": "L",
              "SL": "SL", "STOPLIMIT": "SL", "SL-M": "SL-M", "STOPMARKET": "SL-M"}
SIDE = {"BUY": "B", "B": "B", "SELL": "S", "S": "S"}
PRODUCTS = {"MIS", "NRML", "CNC", "MTF"}
SEGMENTS = {"nse_cm", "bse_cm", "nse_fo", "bse_fo", "mcx_fo"}


@dataclass
class OrderRequest:
    exchange_segment: str          # nse_cm, nse_fo, bse_cm, bse_fo, mcx_fo
    trading_symbol: str            # Kotak pTrdSymbol, e.g. NIFTY25DEC26000CE
    side: str                      # BUY / SELL
    quantity: int                  # in units (lots x lot size), not lots
    product: str = "MIS"           # MIS / NRML / CNC / MTF
    order_type: str = "MARKET"     # MARKET / LIMIT / SL / SL-M
    price: float = 0.0
    trigger_price: float = 0.0
    validity: str = "DAY"          # DAY / IOC
    amo: bool = False
    tag: str | None = None
    ref_price: float | None = None  # LTP used for the value limit check on market orders
    meta: dict = field(default_factory=dict)


class RiskError(Exception):
    pass


class KotakBroker:
    def __init__(self, login: bool = True, dry_run: bool | None = None):
        from neo_api_client import NeoAPI  # imported here so XTS-only use needs no Kotak SDK

        require(KOTAK, "consumer_key")
        self.dry_run = RISK.dry_run if dry_run is None else dry_run
        self.client = NeoAPI(consumer_key=KOTAK.consumer_key, environment=KOTAK.environment)
        self._masters: dict[str, pd.DataFrame] = {}
        self.logged_in = False
        if login:
            self.login()

    # ------------------------------------------------------------------ auth
    def login(self) -> None:
        require(KOTAK, "mobile", "ucc")
        totp = (pyotp.TOTP(KOTAK.totp_secret).now() if KOTAK.totp_secret
                else input("Kotak TOTP (6 digits from authenticator): ").strip())
        r1 = self.client.totp_login(mobile_number=KOTAK.mobile, ucc=KOTAK.ucc, totp=totp)
        if _is_error(r1):
            raise RuntimeError(f"Kotak TOTP login failed: {r1}")
        mpin = KOTAK.mpin or getpass("Kotak MPIN: ")
        r2 = self.client.totp_validate(mpin=mpin)
        if _is_error(r2):
            raise RuntimeError(f"Kotak MPIN validation failed: {r2}")
        self.logged_in = True
        log.info("Kotak Neo login OK (UCC %s, kType=%s)", KOTAK.ucc,
                 (r2.get("data") or {}).get("kType"))

    # ---------------------------------------------------------- scrip master
    def master(self, segment: str = "nse_fo") -> pd.DataFrame:
        """Kotak scrip master for one segment, cached on disk for the day."""
        if segment in self._masters:
            return self._masters[segment]
        path = DATA_DIR / f"kotak_master_{segment}_{date.today():%Y%m%d}.csv"
        if not path.exists():
            url = self.client.scrip_master(exchange_segment=segment)
            if not isinstance(url, str):
                raise RuntimeError(f"Kotak scrip_master failed: {url}")
            log.info("Downloading Kotak %s master", segment)
            resp = httpx.get(url, timeout=60, follow_redirects=True)
            resp.raise_for_status()
            path.write_bytes(resp.content)
        df = pd.read_csv(path, low_memory=False)
        df.columns = [c.strip().rstrip(";").strip() for c in df.columns]
        self._masters[segment] = df
        return df

    def lookup_token(self, segment: str, exchange_token: int | str) -> dict:
        """Find a Kotak instrument by exchange token (pSymbol). For NSE/BSE this
        is the same number XTS calls ExchangeInstrumentID."""
        df = self.master(segment)
        col_tok = _col(df, "pSymbol")
        hit = df[pd.to_numeric(df[col_tok], errors="coerce") == int(exchange_token)]
        if hit.empty:
            raise KeyError(f"Token {exchange_token} not in Kotak {segment} master")
        return hit.iloc[0].to_dict()

    def lookup_symbol(self, segment: str, trading_symbol: str) -> dict:
        df = self.master(segment)
        col = _col(df, "pTrdSymbol")
        hit = df[df[col].astype(str).str.upper() == trading_symbol.upper()]
        if hit.empty:
            raise KeyError(f"{trading_symbol} not in Kotak {segment} master")
        return hit.iloc[0].to_dict()

    # ---------------------------------------------------------------- orders
    def place_order(self, o: OrderRequest) -> dict:
        o = _normalise(o)
        self._risk_check(o)
        payload = dict(
            exchange_segment=o.exchange_segment,
            product=o.product,
            price=_fmt(o.price if o.order_type in ("L", "SL") else 0),
            order_type=o.order_type,
            quantity=str(int(o.quantity)),
            validity=o.validity,
            trading_symbol=o.trading_symbol,
            transaction_type=o.side,
            amo="YES" if o.amo else "NO",
            disclosed_quantity="0",
            trigger_price=_fmt(o.trigger_price if o.order_type in ("SL", "SL-M") else 0),
            tag=o.tag,
        )
        if self.dry_run:
            log.info("[DRY RUN] would place: %s", payload)
            result = {"dry_run": True, "nOrdNo": f"DRY-{int(time.time() * 1000)}", "payload": payload}
        else:
            if not self.logged_in:
                raise RuntimeError("Not logged in to Kotak Neo")
            log.info("Placing order: %s", payload)
            result = self.client.place_order(**payload)
            if _is_error(result):
                log.error("Order rejected: %s", result)
            else:
                log.info("Order placed: %s", result)
        self._journal(o, result)
        return result

    def modify_order(self, order_id: str, price: float, quantity: int, order_type: str = "LIMIT",
                     trigger_price: float = 0, validity: str = "DAY") -> dict:
        ot = ORDER_TYPE[order_type.upper()]
        if self.max_qty_breached(quantity):
            raise RiskError(f"Quantity {quantity} above MAX_ORDER_QTY {RISK.max_order_qty}")
        if self.dry_run:
            log.info("[DRY RUN] would modify %s -> %s @ %s", order_id, quantity, price)
            return {"dry_run": True}
        return self.client.modify_order(order_id=str(order_id), price=_fmt(price), order_type=ot,
                                        quantity=str(int(quantity)), validity=validity,
                                        trigger_price=_fmt(trigger_price))

    def cancel_order(self, order_id: str) -> dict:
        if self.dry_run:
            log.info("[DRY RUN] would cancel %s", order_id)
            return {"dry_run": True}
        return self.client.cancel_order(order_id=str(order_id), isVerify=True)

    # ------------------------------------------------------------- reports
    def order_book(self) -> pd.DataFrame:
        return _to_df(self.client.order_report())

    def trade_book(self) -> pd.DataFrame:
        return _to_df(self.client.trade_report())

    def positions(self) -> pd.DataFrame:
        return _to_df(self.client.positions())

    def holdings(self) -> pd.DataFrame:
        return _to_df(self.client.holdings())

    def limits(self) -> dict:
        return self.client.limits()

    def logout(self) -> None:
        if self.logged_in:
            try:
                self.client.logout()
            finally:
                self.logged_in = False

    # ---------------------------------------------------------------- risk
    @staticmethod
    def max_qty_breached(qty: float) -> bool:
        return bool(RISK.max_order_qty) and qty > RISK.max_order_qty

    def _risk_check(self, o: OrderRequest) -> None:
        if o.quantity <= 0:
            raise RiskError("Quantity must be positive")
        if self.max_qty_breached(o.quantity):
            raise RiskError(f"Quantity {o.quantity} above MAX_ORDER_QTY {RISK.max_order_qty:g}")
        px = o.price if o.order_type in ("L", "SL") else (o.ref_price or 0)
        if RISK.max_order_value and px:
            value = px * o.quantity
            if value > RISK.max_order_value:
                raise RiskError(f"Order value ₹{value:,.2f} above MAX_ORDER_VALUE ₹{RISK.max_order_value:,.2f}")
        if o.order_type in ("L", "SL") and o.price <= 0:
            raise RiskError("Limit/SL orders need a price")
        if o.order_type in ("SL", "SL-M") and o.trigger_price <= 0:
            raise RiskError("SL orders need a trigger price")

    def _journal(self, o: OrderRequest, result: dict) -> None:
        path = DATA_DIR / f"orders_{date.today():%Y-%m-%d}.csv"
        new = not path.exists()
        row = {"time": datetime.now().isoformat(timespec="seconds"), "dry_run": self.dry_run,
               **{k: v for k, v in asdict(o).items() if k != "meta"},
               "order_no": (result or {}).get("nOrdNo"),
               "status": "error" if _is_error(result) else (result or {}).get("stat", "ok"),
               "raw": str(result)[:500]}
        with path.open("a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(row))
            if new:
                w.writeheader()
            w.writerow(row)


# ------------------------------------------------------------------ helpers
def _normalise(o: OrderRequest) -> OrderRequest:
    o.exchange_segment = o.exchange_segment.lower()
    if o.exchange_segment not in SEGMENTS:
        raise RiskError(f"Unknown Kotak segment {o.exchange_segment}")
    o.side = SIDE[o.side.upper()]
    o.order_type = ORDER_TYPE[o.order_type.upper()]
    o.product = o.product.upper()
    if o.product not in PRODUCTS:
        raise RiskError(f"Unknown product {o.product}")
    o.validity = o.validity.upper()
    return o


def _fmt(x: float) -> str:
    return f"{float(x):.2f}"


def _is_error(r) -> bool:
    if not isinstance(r, dict):
        return True
    if r.get("error") or r.get("Error"):
        return True
    return str(r.get("stat", "")).lower() == "not_ok"


def _col(df: pd.DataFrame, name: str) -> str:
    for c in df.columns:
        if c.lower() == name.lower():
            return c
    raise KeyError(f"Column {name} not in Kotak master. Columns: {list(df.columns)[:20]}")


def _to_df(resp) -> pd.DataFrame:
    if isinstance(resp, dict) and isinstance(resp.get("data"), list):
        return pd.DataFrame(resp["data"])
    if isinstance(resp, list):
        return pd.DataFrame(resp)
    log.warning("Unexpected response: %s", str(resp)[:300])
    return pd.DataFrame()
