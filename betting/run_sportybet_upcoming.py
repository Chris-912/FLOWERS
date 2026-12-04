import httpx

url = (
    "https://www.sportybet.com/api/ke/factsCenter/pcUpcomingEvents"
    "?sportId=sr%3Asport%3A5&marketId=186%2C189%2C202%2C188%2C187"
    "&pageSize=100&pageNum=1&todayGames=true&timeline=3.2"
)

headers = {
    "accept": "*/*",
    "accept-language": "en",
    "clientid": "web",
    "operid": "1",
    "platform": "web",
    "referer": "https://www.sportybet.com/ke/sport/tennis/today/",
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

print("Top keys:", list(payload.keys()))
data = payload.get("data")
print("data type:", type(data))
if isinstance(data, dict):
    print("data keys:", list(data.keys()))
    # Often events sit under 'tournaments' -> 'events', or directly under 'events'/'list'
    for k, v in data.items():
        if isinstance(v, list) and v:
            print(f"data['{k}'] len={len(v)}, first keys={list(v[0].keys()) if isinstance(v[0], dict) else type(v[0])}")
elif isinstance(data, list) and data:
    print("data len:", len(data), "first keys:", list(data[0].keys()))
