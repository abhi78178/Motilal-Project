import pickle
from Connect import XTSConnect


def get_xtt():
    with open("credentials.pkl", "rb") as file:
        credentials = pickle.load(file)
    xtt = XTSConnect(credentials["INTERACTIVE_API_KEY"], credentials["INTERACTIVE_API_SECRET"], credentials["SOURCE"], root=credentials["XTS_API_BASE_URL"])
    xtt._set_common_variables(credentials["trade_token"], credentials["USER_ID"], False)
    return xtt, credentials

def get_xtm():
    with open("credentials.pkl", "rb") as file:
        credentials = pickle.load(file)

    xtm = XTSConnect(credentials["MARKET_API_KEY"], credentials["MARKET_API_SECRET"], credentials["SOURCE"],
                     root=credentials["XTS_API_BASE_URL"])
    xtm._set_common_variables(credentials["data_token"], None, False)

    return xtm, credentials
