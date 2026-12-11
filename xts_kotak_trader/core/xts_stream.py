"""Live tick stream from XTS (Socket.IO). Pass a callback that receives
(instrument_id, ltp, raw_message) for each touchline / LTP update."""
from __future__ import annotations

import json
from typing import Callable

import socketio

from .log import get_logger
from .settings import XTS

log = get_logger("xts.stream")

TickHandler = Callable[[int, float, dict], None]


class XTSStream(socketio.Client):
    def __init__(self, token: str, user_id: str, on_tick: TickHandler | None = None):
        super().__init__(reconnection=True, reconnection_attempts=0, reconnection_delay=1,
                         reconnection_delay_max=30, logger=False, engineio_logger=False)
        self.token, self.user_id = token, user_id
        self.on_tick = on_tick or (lambda i, p, m: print(f"{i}: {p}"))
        self.on("connect", lambda: log.info("XTS stream connected"))
        self.on("disconnect", lambda: log.warning("XTS stream disconnected"))
        self.on("error", lambda d: log.error("XTS stream error: %s", d))
        for ev in ("1501-json-full", "1501-json-partial", "1512-json-full", "1512-json-partial"):
            self.on(ev, self._handle)

    def _handle(self, data):
        try:
            msg = json.loads(data) if isinstance(data, str) else data
            if not isinstance(msg, dict):
                return
            inst = msg.get("ExchangeInstrumentID")
            t = msg.get("Touchline") or msg
            ltp = t.get("LastTradedPrice")
            if inst is not None and ltp is not None:
                self.on_tick(int(inst), float(ltp), msg)
        except Exception as e:  # never let one bad tick kill the stream
            log.exception("Tick handler error: %s", e)

    def start(self, block: bool = True):
        url = (f"{XTS.root_url}/?token={self.token}&userID={self.user_id}"
               f"&publishFormat=JSON&broadcastMode={XTS.broadcast_mode}")
        self.connect(url, transports=["websocket"], socketio_path="/apimarketdata/socket.io")
        if block:
            self.wait()
