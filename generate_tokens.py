import pickle
from Connect import XTSConnect

# Credentials for Market Data API
MARKET_API_KEY = "0e4073b7d8a13fc1b20818"
MARKET_API_SECRET = "Edum055#2D"

# Common credentials
USER_ID = "EBOM037881"
CLIENT_ID = "EBOM037881"

SOURCE = "WEBAPI"
XTS_API_BASE_URL = "https://moxts.motilaloswal.com/:3000"


def generate_data_token(api_key, api_secret, source):
    xts = XTSConnect(api_key, api_secret, source, root=XTS_API_BASE_URL)
    response = xts.marketdata_login()

    if "token" in response['result']:
        return response['result']['token']
    else:
        raise Exception("Failed to generate data token: " + response['description'])


def main():
    try:
        data_token = generate_data_token(MARKET_API_KEY, MARKET_API_SECRET, SOURCE)

        credentials = {
            "MARKET_API_KEY": MARKET_API_KEY,
            "MARKET_API_SECRET": MARKET_API_SECRET,
            "USER_ID": USER_ID,
            "CLIENT_ID": CLIENT_ID,
            "SOURCE": SOURCE,
            "XTS_API_BASE_URL": XTS_API_BASE_URL,
            "data_token": data_token
        }

        with open("credentials.pkl", "wb") as file:
            pickle.dump(credentials, file)

        print("Data token generated and stored successfully.")
        print("Data Token: ", data_token)

    except Exception as e:
        print("Error generating data token:", str(e))


if __name__ == "__main__":
    main()