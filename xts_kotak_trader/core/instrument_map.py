"""Map an XTS instrument (segment + ExchangeInstrumentID) to the Kotak Neo
segment and trading symbol needed to place the order.

Both brokers key NSE/BSE instruments by the exchange's own token, so the
XTS ExchangeInstrumentID equals Kotak's pSymbol. The mapper looks the token
up in Kotak's scrip master and cross-checks the underlying name so a wrong
match fails loudly instead of sending an order for the wrong contract."""
from __future__ import annotations

from dataclasses import dataclass

from .kotak_broker import KotakBroker
from .log import get_logger

log = get_logger("mapper")

XTS_TO_KOTAK_SEG = {
    1: "nse_cm", "NSECM": "nse_cm",
    2: "nse_fo", "NSEFO": "nse_fo",
    11: "bse_cm", "BSECM": "bse_cm",
    12: "bse_fo", "BSEFO": "bse_fo",
    51: "mcx_fo", "MCXFO": "mcx_fo",
}


@dataclass(frozen=True)
class KotakInstrument:
    exchange_segment: str
    trading_symbol: str
    token: int
    lot_size: int
    name: str


class InstrumentMapper:
    def __init__(self, broker: KotakBroker):
        self.broker = broker
        self._cache: dict[tuple, KotakInstrument] = {}

    def from_xts(self, xts_segment, instrument_id: int, expect_name: str | None = None) -> KotakInstrument:
        key = (xts_segment, int(instrument_id))
        if key in self._cache:
            return self._cache[key]
        seg_key = xts_segment.upper() if isinstance(xts_segment, str) else xts_segment
        k_seg = XTS_TO_KOTAK_SEG.get(seg_key)
        if not k_seg:
            raise ValueError(f"No Kotak segment for XTS segment {xts_segment}")
        row = self.broker.lookup_token(k_seg, instrument_id)
        inst = KotakInstrument(
            exchange_segment=k_seg,
            trading_symbol=str(_get(row, "pTrdSymbol")).strip(),
            token=int(instrument_id),
            lot_size=int(float(_get(row, "lLotSize", 1) or 1)),
            name=str(_get(row, "pSymbolName", "")).strip(),
        )
        if expect_name and inst.name and expect_name.upper() not in (inst.name.upper(), inst.trading_symbol.upper()) \
                and not inst.trading_symbol.upper().startswith(expect_name.upper()):
            raise ValueError(
                f"Token {instrument_id} maps to {inst.trading_symbol} ({inst.name}) in Kotak, "
                f"expected {expect_name}. Not trading on a mismatched contract.")
        log.info("XTS %s:%s -> Kotak %s %s (lot %s)", xts_segment, instrument_id,
                 inst.exchange_segment, inst.trading_symbol, inst.lot_size)
        self._cache[key] = inst
        return inst

    def from_xts_instrument(self, xts_inst: dict) -> KotakInstrument:
        """Accepts the dict XTS returns from get_option_symbol / get_future_symbol."""
        return self.from_xts(xts_inst["ExchangeSegment"], xts_inst["ExchangeInstrumentID"],
                             expect_name=xts_inst.get("Name"))


def _get(row: dict, name: str, default=None):
    for k, v in row.items():
        if k.lower() == name.lower():
            return v
    if default is not None:
        return default
    raise KeyError(f"{name} missing in Kotak master row: {list(row)[:15]}")
