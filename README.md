# Pashupati XTS Enhanced SDK

Enhanced version of XTS Symphony SDK with modern Python practices, improved error handling, and streaming capabilities.

## 🚀 Quick Start Guide

### Step 1: Setup Configuration
1. Copy `config.ini` and update with your XTS server details:
   ```ini
   [user]
   source=WEBAPI

   [SSL]
   disable_ssl=True

   [root_url]
   root=http://YOUR_XTS_SERVER:PORT
   broadcastMode=Full
   ```

### Step 2: Generate Tokens
Before using any trading or market data functions, you **MUST** generate authentication tokens:

```bash
python generate_tokens.py
```

This will:
- Create `credentials.pkl` file with your tokens
- Generate both **trade token** (for placing orders) and **data token** (for market data)
- Store all credentials securely for future use

### Step 3: Use in Your Trading Code
After generating tokens, you can use the enhanced SDK in any Python script:

```python
from helper import get_xtt, get_xtm

# Get trading client (for placing orders, checking positions, etc.)
xtt, credentials = get_xtt()

# Get market data client (for quotes, OHLC, option chains, etc.)
xtm, credentials = get_xtm()
```

## 📊 Common Usage Examples

### Fetching Live Quotes
```python
from helper import get_xtm
import json

xtm, credentials = get_xtm()

# Get NIFTY quote
response = xtm.get_quote(
    Instruments=[{'exchangeSegment': 1, 'exchangeInstrumentID': 26000}],
    xtsMessageCode=1502,
    publishFormat='JSON'
)

if response['type'] == 'success':
    quote_data = json.loads(response['result']['listQuotes'][0])
    ltp = quote_data['Touchline']['LastTradedPrice']
    print(f"NIFTY LTP: {ltp}")
```

### Getting OHLC Data
```python
from helper import get_xtm
import datetime

xtm, credentials = get_xtm()

# Get NIFTY hourly OHLC for last 5 days
from_date = (datetime.datetime.now() - datetime.timedelta(days=5)).strftime('%b %d %Y 101000')
to_date = datetime.datetime.now().strftime('%b %d %Y 154000')

response = xtm.get_ohlc(
    exchangeSegment=1,  # NSE
    exchangeInstrumentID=26000,  # NIFTY
    startTime=from_date,
    endTime=to_date,
    compressionValue=3600  # 1 hour bars
)
```

### Placing Orders
```python
from helper import get_xtt

xtt, credentials = get_xtt()

# Place a market order
response = xtt.place_order(
    exchangeSegment=xtt.EXCHANGE_NSEFO,
    exchangeInstrumentID=12345,  # Option instrument ID
    productType=xtt.PRODUCT_MIS,
    orderType=xtt.ORDER_TYPE_MARKET,
    orderSide=xtt.TRANSACTION_TYPE_BUY,
    timeInForce=xtt.VALIDITY_DAY,
    disclosedQuantity=0,
    orderQuantity=75,  # Lot size
    limitPrice=0,
    stopPrice=0,
    orderUniqueIdentifier=f"{int(time.time())}",
    clientID=credentials["CLIENT_ID"]
)
```

### Getting Positions
```python
from helper import get_xtt

xtt, credentials = get_xtt()

# Get net positions
positions = xtt.get_position_netwise(clientID=credentials["CLIENT_ID"])
print(positions)
```

### Square Off Positions
```python
from helper import get_xtt

xtt, credentials = get_xtt()

# Square off a specific position
response = xtt.squareoff_position(
    exchangeSegment=xtt.EXCHANGE_NSEFO,
    exchangeInstrumentID=12345,
    productType=xtt.PRODUCT_MIS,
    squareoffMode=xtt.SQUAREOFF_NETWISE,
    positionSquareOffQuantityType=xtt.SQUAREOFFQUANTITY_EXACTQUANTITY,
    squareOffQtyValue=75,
    blockOrderSending=False,
    cancelOrders=False,
    clientID=credentials["CLIENT_ID"]
)
```

## 🔄 Real-Time Streaming

### Market Data Streaming
```python
from MarketDataSocketClient import MDSocket_io
from helper import get_xtm

xtm, credentials = get_xtm()

# Initialize streaming client
soc = MDSocket_io(credentials["data_token"], credentials["USER_ID"])

# Subscribe to instruments
instruments = [{'exchangeSegment': 1, 'exchangeInstrumentID': 26000}]  # NIFTY
response = xtm.send_subscription(instruments, 1502)

# Connect and start streaming
soc.connect()
```

### Trade Streaming
```python
from InteractiveSocketClient import OrderSocket_io
from helper import get_xtt

xtt, credentials = get_xtt()

# Initialize trade streaming
trade_socket = OrderSocket_io(credentials["trade_token"], credentials["USER_ID"])
trade_socket.connect()
```

## 🛠️ Enhanced Features

### Automatic Error Handling
- **Custom Exception Classes**: Better error messages and handling
- **Token Management**: Automatic token refresh and validation
- **Connection Retry**: Built-in retry mechanisms

### Configuration Management
- **Environment-based configs**: Easy switching between test/live environments
- **Credential security**: Tokens stored securely, never in code

### Streaming Capabilities
- **Real-time market data**: Live price feeds, order book updates
- **Trade confirmations**: Instant order status updates
- **Multi-instrument**: Stream multiple instruments simultaneously

## 📁 File Structure

```
├── Connect.py                   # Enhanced XTS client with better error handling
├── Exception.py                 # Custom exception classes
├── helper.py                    # Easy connection utilities
├── generate_tokens.py           # Token generation and management
├── InteractiveSocketClient.py   # Real-time trading socket client
├── MarketDataSocketClient.py    # Market data streaming client
├── streaming_data.py            # Market data streaming example
├── streaming_trades.py          # Trade streaming example
├── config.ini                   # Configuration file
└── requirements.txt             # Dependencies
```

## ⚠️ Important Notes

1. **Always run `generate_tokens.py` first** - No trading functions will work without valid tokens
2. **Token expiry** - Tokens expire daily, regenerate as needed
3. **Network connectivity** - Ensure stable connection to XTS servers
4. **Risk management** - Always implement proper position sizing and stop losses
5. **Testing** - Test thoroughly in development environment before live trading

 

**Internal Use Only** - Pashupati Capital Services
