import requests
import json
import sys

# ─────────────────────────────────────────────
# CONFIG — update cookie when session expires
# ─────────────────────────────────────────────
SESSION_COOKIE = "s%3Ar4Uwoqza-xyTEETC8UnNeK9jVPx_DiBe.ZueYLzHG5OMGsKXVAjSbaNzzjNHfMltwrxDl%2FUdakxY"

BASE_URL = "https://okto-admin.okto.tech"

HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "en-GB,en-US;q=0.9,en;q=0.8",
    "referer": f"{BASE_URL}/resources/onboarding-service-token",
    "user-agent": "Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Mobile Safari/537.36",
}

COOKIES = {
    "okto-admin": SESSION_COOKIE,
}

# ─────────────────────────────────────────────


def get_token_id(token_address: str) -> dict:
    url = f"{BASE_URL}/api/resources/onboarding-service-token/actions/list"
    params = {
        "page": 1,
        "filters.address": token_address,
    }

    response = requests.get(url, headers=HEADERS, cookies=COOKIES, params=params)

    if response.status_code == 401:
        return {"error": "Session expired. Update SESSION_COOKIE in the script."}

    if response.status_code != 200:
        return {"error": f"Request failed with status {response.status_code}", "body": response.text}

    data = response.json()

    records = data.get("records", [])
    if not records:
        return {"error": f"No token found for address: {token_address}"}

    # Extract token ID and key fields from first match
    record = records[0]
    params_data = record.get("params", {})

    return {
        "token_id": params_data.get("id"),
        "address": params_data.get("address"),
        "name": params_data.get("name"),
        "symbol": params_data.get("symbol"),
        "network_id": params_data.get("networkId"),
        "is_active": params_data.get("isActive"),
        "raw": params_data,  # full record if you need more fields
    }


def main():
    if len(sys.argv) < 2:
        # Interactive mode
        token_address = input("Enter token address: ").strip()
    else:
        token_address = sys.argv[1].strip()

    if not token_address:
        print("Error: token address is required.")
        sys.exit(1)

    print(f"\nLooking up: {token_address}\n")
    result = get_token_id(token_address)

    if "error" in result:
        print(f"ERROR: {result['error']}")
        if "body" in result:
            print(result["body"])
        sys.exit(1)

    print(f"Token ID  : {result['token_id']}")
    print(f"Name      : {result['name']}")
    print(f"Symbol    : {result['symbol']}")
    print(f"Address   : {result['address']}")
    print(f"Network ID: {result['network_id']}")
    print(f"Active    : {result['is_active']}")


if __name__ == "__main__":
    main()
