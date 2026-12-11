"""Central settings, loaded once from .env at the project root."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
LOG_DIR = PROJECT_ROOT / "logs"
SESSION_DIR = PROJECT_ROOT / ".session"

load_dotenv(PROJECT_ROOT / ".env")


def _bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    if v is None or v.strip() == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "y")


def _float(name: str, default: float) -> float:
    v = os.getenv(name, "").strip()
    return float(v) if v else default


@dataclass(frozen=True)
class XTSSettings:
    root_url: str = os.getenv("XTS_ROOT_URL", "").rstrip("/")
    api_key: str = os.getenv("XTS_MARKET_API_KEY", "")
    api_secret: str = os.getenv("XTS_MARKET_API_SECRET", "")
    source: str = os.getenv("XTS_SOURCE", "WEBAPI")
    user_id: str = os.getenv("XTS_USER_ID", "")
    disable_ssl: bool = _bool("XTS_DISABLE_SSL", True)
    broadcast_mode: str = os.getenv("XTS_BROADCAST_MODE", "Full")


@dataclass(frozen=True)
class KotakSettings:
    consumer_key: str = os.getenv("KOTAK_CONSUMER_KEY", "")
    environment: str = os.getenv("KOTAK_ENVIRONMENT", "prod")
    mobile: str = os.getenv("KOTAK_MOBILE", "")
    ucc: str = os.getenv("KOTAK_UCC", "")
    mpin: str = os.getenv("KOTAK_MPIN", "")
    totp_secret: str = os.getenv("KOTAK_TOTP_SECRET", "")


@dataclass(frozen=True)
class RiskSettings:
    dry_run: bool = _bool("DRY_RUN", True)
    max_order_qty: float = _float("MAX_ORDER_QTY", 0)
    max_order_value: float = _float("MAX_ORDER_VALUE", 0)


XTS = XTSSettings()
KOTAK = KotakSettings()
RISK = RiskSettings()

for d in (DATA_DIR, LOG_DIR, SESSION_DIR):
    d.mkdir(exist_ok=True)


def require(obj, *fields: str) -> None:
    """Raise a clear error if any required setting is blank."""
    missing = [f for f in fields if not getattr(obj, f)]
    if missing:
        raise RuntimeError(
            f"Missing settings in .env for {type(obj).__name__}: {', '.join(missing)}"
        )
