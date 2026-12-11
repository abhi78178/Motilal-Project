import logging
from datetime import date

from .settings import LOG_DIR

_configured = False


def get_logger(name: str) -> logging.Logger:
    global _configured
    if not _configured:
        fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s")
        root = logging.getLogger()
        root.setLevel(logging.INFO)
        fh = logging.FileHandler(LOG_DIR / f"{date.today():%Y-%m-%d}.log", encoding="utf-8")
        fh.setFormatter(fmt)
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(fh)
        root.addHandler(sh)
        # keep third-party noise down
        for noisy in ("httpx", "httpcore", "urllib3", "socketio", "engineio"):
            logging.getLogger(noisy).setLevel(logging.WARNING)
        _configured = True
    return logging.getLogger(name)
