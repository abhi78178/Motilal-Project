# XTS + Kotak Neo Trader

Market data from **XTS** (Motilal Oswal XTS server), order placement through **Kotak Neo** (`kotakneoapi` 3.x).

```
XTS  ──quotes / OHLC / ticks──►  your strategy  ──OrderRequest──►  Kotak Neo
            │                                                         ▲
            └── ExchangeInstrumentID ──► InstrumentMapper ──► Kotak trading symbol
```

**Safety first:** `DRY_RUN=true` is the default. Orders are logged to `logs/` and `data/orders_YYYY-MM-DD.csv` but never sent until you set `DRY_RUN=false` in `.env`. Every order is also checked against `MAX_ORDER_QTY` and `MAX_ORDER_VALUE`.

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows   (Linux/Mac: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env            # Linux/Mac: cp .env.example .env
```

Fill in `.env`:

| Setting | Where to get it |
|---|---|
| `XTS_ROOT_URL`, `XTS_MARKET_API_KEY`, `XTS_MARKET_API_SECRET`, `XTS_USER_ID` | Your XTS market-data app (same values the old `generate_tokens.py` used) |
| `KOTAK_CONSUMER_KEY` | NEO app/web → Invest → Trade API → API Dashboard |
| `KOTAK_MOBILE` | Registered mobile with country code, e.g. `+919876543210` |
| `KOTAK_UCC` | NEO → Profile (Unique Client Code) |
| `KOTAK_MPIN` | Your 6-digit MPIN (leave blank to be prompted) |
| `KOTAK_TOTP_SECRET` | Optional. The base32 secret behind the TOTP QR you registered. If set, login is fully automatic; if blank you type the 6-digit TOTP each run. |

TOTP must be registered once on Kotak's side before the API login works.

Then check everything:

```bash
python scripts/check_setup.py
```

## Daily use

**Fetch data (XTS)**
```bash
python scripts/fetch_data.py ltp --seg NSECM --id 26000                      # NIFTY spot
python scripts/fetch_data.py ohlc --seg NSECM --id 26000 --days 5 --interval 300
python scripts/fetch_data.py expiries --symbol NIFTY
python scripts/fetch_data.py option --symbol NIFTY --expiry 29Dec2026 --strike 26000 --type CE
python scripts/fetch_data.py master --seg NSECM --seg NSEFO                  # -> data/xts_master.csv
python scripts/stream_ltp.py --seg NSECM --id 26000 --id 26001               # live ticks
```

**Place orders (Kotak Neo)** — asks for confirmation unless `--yes`:
```bash
# by XTS instrument id (auto-mapped to the Kotak symbol, lots -> quantity)
python scripts/place_order.py --xts-seg NSEFO --xts-id 61203 --side BUY --lots 1 --type LIMIT --price 120

# by Kotak trading symbol
python scripts/place_order.py --kotak-seg nse_cm --symbol SBIN-EQ --side BUY --qty 1 --product CNC

python scripts/book.py orders | trades | positions | holdings | limits
python scripts/book.py cancel --order-id <order no>
```

**End-to-end example**: NIFTY spot → ATM option → LTP from XTS → 1-lot limit order on Kotak:
```bash
python examples/atm_option_order.py --underlying NIFTY --type CE --lots 1
```

## Using it in your own strategy

```python
from core.xts_data import XTSData
from core.kotak_broker import KotakBroker, OrderRequest
from core.instrument_map import InstrumentMapper

xts = XTSData()                       # logs in once, token cached for the day
kb = KotakBroker()                    # TOTP + MPIN login
mapper = InstrumentMapper(kb)

opt = xts.option_instrument("NIFTY", "29Dec2026", "CE", 26000)
ltp = xts.ltp("NSEFO", opt["ExchangeInstrumentID"])
k = mapper.from_xts_instrument(opt)   # -> Kotak segment, trading symbol, lot size

kb.place_order(OrderRequest(
    exchange_segment=k.exchange_segment, trading_symbol=k.trading_symbol,
    side="BUY", quantity=k.lot_size, product="MIS",
    order_type="LIMIT", price=round(ltp * 1.005, 1),
))
```

Your existing strategy files can be ported by replacing `get_xtm()` with `XTSData()` (use `xts.client` for the raw XTS SDK) and replacing `xtt.place_order(...)` with `kb.place_order(OrderRequest(...))`.

## How instrument mapping works

For NSE and BSE, the XTS `ExchangeInstrumentID` is the exchange's own token, and Kotak's scrip master stores the same token in `pSymbol`. The mapper looks the token up in Kotak's master (downloaded once a day into `data/`) and, when the underlying name is known, cross-checks it. On a mismatch it raises an error rather than trade the wrong contract. **Verify a few contracts in dry-run before going live**, especially for MCX, where the tokens may not line up.

## Layout

```
core/
  settings.py        .env loading (XTS, Kotak, risk limits)
  xts_data.py        XTS login + token cache, quotes, LTP, OHLC -> DataFrame, option/future lookup, master
  xts_stream.py      XTS Socket.IO live ticks with a callback
  kotak_broker.py    Kotak Neo login, place/modify/cancel, books, risk checks, dry run, order journal
  instrument_map.py  XTS instrument -> Kotak trading symbol
xts_sdk/             XTS Connect SDK from the old project (config now from .env, requests time out)
scripts/             command-line tools above
examples/            end-to-end example
tests/               offline tests (python -m pytest -q)
```

## Kotak Neo notes (kotakneoapi 3.0.13)

- Segments: `nse_cm`, `bse_cm`, `nse_fo`, `bse_fo`, `mcx_fo`. Products: `CNC`, `MIS`, `NRML`, `MTF`.
- Order types: `MARKET`→`MKT`, `LIMIT`→`L`, `SL`, `SL-M`. Validity: `DAY`, `IOC`.
- Bracket and cover orders are not supported in the 3.x SDK.
- Quantity is in units (lots × lot size), not lots.
- Kotak's older `kotak-neo-api-v2` package was archived in September 2026, so this project uses `kotakneoapi`.
- If Kotak requires a whitelisted IP for API access, add your machine's IP in the API Dashboard.

Internal use only — Pashupati Capital Services.
