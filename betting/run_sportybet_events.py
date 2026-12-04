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
    tournaments = resp.json().get("data", {}).get("tournaments", [])

total_events = sum(len(t.get("events", [])) for t in tournaments)
print("Total events across tournaments:", total_events)

sample_event = next(
    (ev for t in tournaments for ev in t.get("events", [])), None
)
if sample_event:
    for k, v in sample_event.items():
        if k != "markets":
            print(f"{k}: {v}")

    for m in sample_event.get("markets", []):
        if str(m.get("id")) == "186" or str(m.get("marketId")) == "186":
            print("Market 186:", m)
