import httpx

url = (
    "https://www.sportybet.com/api/ke/factsCenter/popularAndSportList"
    "?sportId=sr%3Asport%3A5&_t=1796319881381"
)

headers = {
    "accept": "*/*",
    "accept-language": "en",
    "clientid": "web",
    "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
    "operid": "1",
    "platform": "web",
    "referer": "https://www.sportybet.com/ke/sport/tennis/",
    "sporty-referer": "utm_source=https://www.google.com/",
    "user-agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        " (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
}

with httpx.Client(headers=headers, timeout=15.0) as client:
    resp = client.get(url)
    resp.raise_for_status()
    payload = resp.json()

print("Top-level type:", type(payload))
if isinstance(payload, dict):
    print("Top-level keys:", list(payload.keys()))
    data = payload.get("data")
    if isinstance(data, dict):
        print("data keys:", list(data.keys()))
    elif isinstance(data, list) and data:
        print("First item keys in data:", list(data[0].keys()))
