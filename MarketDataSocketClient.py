import configparser
import os
from datetime import datetime
import json
import socketio


class MDSocket_io(socketio.Client):
    """Socket.IO client for XTS Market Data."""

    def __init__(
        self,
        token,
        userID,
        reconnection=True,
        reconnection_attempts=0,
        reconnection_delay=1,
        reconnection_delay_max=50000,
        randomization_factor=0.5,
        logger=False,
        binary=False,
        json=None,
        **kwargs
    ):
        super().__init__(
            reconnection=reconnection,
            reconnection_attempts=reconnection_attempts,
            reconnection_delay=reconnection_delay,
            reconnection_delay_max=reconnection_delay_max,
            randomization_factor=randomization_factor,
            logger=logger,
            engineio_logger=logger,
            **kwargs
        )

        self.eventlistener = self

        self.on("connect", self.on_connect)
        self.on("message", self.on_message)

        self.on("1501-json-full", self.on_message1501_json_full)
        self.on("1501-json-partial", self.on_message1501_json_partial)

        self.on("1502-json-full", self.on_message1502_json_full)
        self.on("1502-json-partial", self.on_message1502_json_partial)

        self.on("1505-json-full", self.on_message1505_json_full)
        self.on("1505-json-partial", self.on_message1505_json_partial)

        self.on("1507-json-full", self.on_message1507_json_full)

        self.on("1510-json-full", self.on_message1510_json_full)
        self.on("1510-json-partial", self.on_message1510_json_partial)

        self.on("1512-json-full", self.on_message1512_json_full)
        self.on("1512-json-partial", self.on_message1512_json_partial)

        self.on("1105-json-full", self.on_message1105_json_full)
        self.on("1105-json-partial", self.on_message1105_json_partial)

        self.on("disconnect", self.on_disconnect)
        self.on("error", self.on_error)

        curr_dir = os.getcwd()
        config_parser = configparser.ConfigParser()
        config_file_path = os.path.join(curr_dir, "config.ini")
        config_parser.read(config_file_path)

        self.port = config_parser.get("root_url", "root")
        self.userID = userID
        self.broadcastMode = config_parser.get("root_url", "broadcastMode")
        self.token = token
        publish_format = "JSON"

        self.connection_url = (
            f"{self.port}/?token={token}"
            f"&userID={self.userID}"
            f"&publishFormat={publish_format}"
            f"&broadcastMode={self.broadcastMode}"
        )

    def connect(
        self,
        url=None,
        headers=None,
        transports=None,
        namespaces=None,
        socketio_path="/apimarketdata/socket.io",
        **kwargs
    ):
        """Connect to Socket.IO server."""
        if headers is None:
            headers = {}

        if transports is None:
            transports = ["websocket"]

        if url is None:
            url = self.connection_url

        super().connect(
            url,
            headers=headers,
            transports=transports,
            namespaces=namespaces,
            socketio_path=socketio_path
        )
        self.wait()

    def on_connect(self):
        print("Market Data Socket connected successfully!")

    def on_message(self, data):
        print("I received a message! " + str(data))

    def on_message1501_json_full(self, data):
        try:
            message = json.loads(data) if isinstance(data, str) else data

            instrument = message.get("ExchangeInstrumentID")

            touchline = message.get("Touchline", {})
            ltp = touchline.get("LastTradedPrice", message.get("LastTradedPrice"))
            ltt = touchline.get("LastTradedTime", message.get("LastTradedTime"))

            print(f"[1501-json-full] Instrument: {instrument}, LTP: {ltp}, LTT: {ltt}")

        except Exception as e:
            print("Error in 1501-json-full:", e, data)

    def on_message1501_json_partial(self, data):
        now = datetime.now().strftime("%H:%M:%S")
        print(now, "in main 1501 partial Level1,Touchline message! " + str(data))

    def on_message1502_json_full(self, data):
        print("I received a 1502 Market depth message! " + str(data))

    def on_message1502_json_partial(self, data):
        print("I received a 1502 partial message! " + str(data))

    def on_message1505_json_full(self, data):
        print("I received a 1505 Candle data message! " + str(data))

    def on_message1505_json_partial(self, data):
        print("I received a 1505 partial message! " + str(data))

    def on_message1507_json_full(self, data):
        print("I received a 1507 MarketStatus message! " + str(data))

    def on_message1510_json_full(self, data):
        print("I received a 1510 Open interest message! " + str(data))

    def on_message1510_json_partial(self, data):
        print("I received a 1510 partial message! " + str(data))

    def on_message1512_json_full(self, data):
        print("I received a 1512 LTP message! " + str(data))

    def on_message1512_json_partial(self, data):
        print("I received a 1512 partial message! " + str(data))

    def on_message1105_json_full(self, data):
        pass

    def on_message1105_json_partial(self, data):
        pass

    def on_disconnect(self):
        print("Market Data Socket disconnected!")

    def on_error(self, data):
        print("Market Data Error", data)

    def get_emitter(self):
        return self.eventlistener