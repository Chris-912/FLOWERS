from dataclasses import dataclass
from difflib import SequenceMatcher
import re
import sys
import time
import unicodedata
import httpx

TOTAL_BUDGET = 10000.0
POLL_INTERVAL = 30
MIN_PROFIT_MARGIN = 0.0

BETIKA_BASE_URL = (
    "https://api.betika.com/v1/uo/matches"
    "?page={page}&limit=50&tab=&sub_type_id=1,186,340&sport_id=28&sort_id=1&period_id=-1&esports=false"
)

SPORTYBET_BASE_URL = (
    "https://www.sportybet.com/api/ke/factsCenter/pcUpcomingEvents"
    "?sportId=sr%3Asport%3A5&marketId=186&pageSize=100&pageNum={page}&todayGames=true&timeline=3.2"
)

BETIKA_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "en-US,en;q=0.9",
    "origin": "https://www.betika.com",
    "referer": "https://www.betika.com/",
    "user-agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        " (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
}

SPORTYBET_HEADERS = {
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

@dataclass
class PlayerName:
  raw: str
  surname: str
  initials: set[str]
  tokens: set[str]


def strip_accents(text: str) -> str:
  normalized = unicodedata.normalize("NFKD", text)
  return "".join(ch for ch in normalized if not unicodedata.combining(ch))


def parse_player(raw_name: str) -> PlayerName:
  """Parses a single tennis player's name into normalized tokens, surname, and initials."""
  cleaned = strip_accents(raw_name.lower())
  cleaned = re.sub(r"[^a-z\s-]", " ", cleaned)
  cleaned = cleaned.replace("-", " ")
  parts = [p for p in cleaned.split() if p]

  if not parts:
    return PlayerName(raw=raw_name, surname="", initials=set(), tokens=set())

  initials = {p[0] for p in parts if len(p) == 1}
  word_parts = [p for p in parts if len(p) > 1]

  # In tennis feeds, surname is commonly either the first word ("McGiffin T")
  # or the last word ("T McGiffin"). Pick the word token; if ambiguous, keep all.
  if word_parts:
    # Prefer the longer word token if one is a middle name/particle, else first/last
    surname = max(word_parts, key=len)
    for p in parts:
      if len(p) > 1 and p != surname:
        initials.add(p[0])
  else:
    surname = parts[0]

  return PlayerName(
      raw=raw_name.strip(),
      surname=surname,
      initials=initials,
      tokens=set(parts),
  )


def split_side_players(side_text: str) -> list[PlayerName]:
  """Splits a singles player or doubles pair ('A / B' or 'A & B') into PlayerName objects."""
  chunks = re.split(r"\s*(?:/|&|\+|\bvs\.?\b)\s*", side_text.strip(), flags=re.I)
  players = [parse_player(chunk) for chunk in chunks if chunk.strip()]
  return [p for p in players if p.surname or p.initials]


def player_similarity(p1: PlayerName, p2: PlayerName) -> float:
  """Computes similarity between two players while blocking conflicting initials."""
  if not p1.surname or not p2.surname:
    return 0.0

  surname_ratio = SequenceMatcher(None, p1.surname, p2.surname).ratio()
  if surname_ratio < 0.80:
    return 0.0

  # If both sides provide initials and they share no common initial,
  # treat as likely different players (e.g., T. Smith vs J. Smith).
  if p1.initials and p2.initials and p1.initials.isdisjoint(p2.initials):
    return 0.25 * surname_ratio

  initial_bonus = 0.15 if (p1.initials & p2.initials) else 0.0
  return min(1.0, (0.85 * surname_ratio) + initial_bonus)


def side_similarity(side_a: str, side_b: str) -> float:
  """Computes best alignment score between singles or doubles sides."""
  players_a = split_side_players(side_a)
  players_b = split_side_players(side_b)

  if not players_a or not players_b:
    return 0.0

  # Singles
  if len(players_a) == 1 and len(players_b) == 1:
    return player_similarity(players_a[0], players_b[0])

  # Doubles: try both partner orderings (A1-B1 + A2-B2 vs A1-B2 + A2-B1)
  n = min(len(players_a), len(players_b))
  if n < 2:
    return max(
        player_similarity(pa, pb) for pa in players_a for pb in players_b
    ) * 0.75

  direct_avg = sum(
      player_similarity(players_a[i], players_b[i]) for i in range(n)
  ) / len(players_a)
  swapped_avg = sum(
      player_similarity(players_a[i], players_b[n - 1 - i]) for i in range(n)
  ) / len(players_a)

  # Penalize if singles vs doubles mismatch in player count
  count_penalty = 0.85 if len(players_a) != len(players_b) else 1.0
  return max(direct_avg, swapped_avg) * count_penalty


def match_tennis_events(
    event_a: dict, event_b: dict, min_side_score: float = 0.78
) -> tuple[bool, bool, float]:
  """Compares two parsed matches (`side_1`, `side_2`).

  Returns:
      (is_match, sides_swapped, confidence_score)
      - is_match: True if both sides align reliably
      - sides_swapped: False if (A1~B1 and A2~B2); True if (A1~B2 and A2~B1)
      - confidence_score: average side match score in [0.0, 1.0]
  """
  a1, a2 = event_a["side_1"], event_a["side_2"]
  b1, b2 = event_b["side_1"], event_b["side_2"]

  straight_s1 = side_similarity(a1, b1)
  straight_s2 = side_similarity(a2, b2)
  straight_score = (straight_s1 + straight_s2) / 2.0
  straight_ok = straight_s1 >= min_side_score and straight_s2 >= min_side_score

  swapped_s1 = side_similarity(a1, b2)
  swapped_s2 = side_similarity(a2, b1)
  swapped_score = (swapped_s1 + swapped_s2) / 2.0
  swapped_ok = swapped_s1 >= min_side_score and swapped_s2 >= min_side_score

  if straight_ok and (not swapped_ok or straight_score >= swapped_score):
    return True, False, round(straight_score, 3)

  if swapped_ok:
    return True, True, round(swapped_score, 3)

  return False, False, round(max(straight_score, swapped_score), 3)

def fetch_all_betika_tennis() -> list[dict]:
  parsed_matches = []
  page = 1
  with httpx.Client(headers=BETIKA_HEADERS, timeout=15.0) as client:
    while True:
      url = BETIKA_BASE_URL.format(page=page)
      try:
        res = client.get(url)
        if res.status_code != 200:
          break
        data = res.json()
        matches = data.get("data") or data.get("matches") or []
        if not matches:
          break
        for item in matches:
          try:
            market = next(
                (m for m in item.get("odds", []) if str(m.get("sub_type_id")) == "186"),
                None,
            )
            selections = market.get("odds", []) if market else []
            s1 = selections[0]["odd_key"] if len(selections) > 0 and selections[0].get("odd_key") else item.get("home_team", "Side 1")
            s2 = selections[1]["odd_key"] if len(selections) > 1 and selections[1].get("odd_key") else item.get("away_team", "Side 2")
            o1 = float(selections[0]["odd_value"] if len(selections) > 0 else item.get("home_odd", 0.0))
            o2 = float(selections[1]["odd_value"] if len(selections) > 1 else item.get("away_odd", 0.0))
            if o1 > 1.0 and o2 > 1.0:
              parsed_matches.append({
                  "bookie": "Betika", "match": f"{s1} vs {s2}",
                  "side_1": s1, "side_2": s2, "odds_1": o1, "odds_2": o2,
              })
          except (KeyError, ValueError, TypeError):
            continue
        page += 1
        time.sleep(0.3)
      except Exception as err:
        print(f"[!] Error fetching Betika page {page}: {err}")
        break
  return parsed_matches

def extract_sportybet_sides(event: dict) -> tuple[str | None, str | None]:
  s1 = event.get("homeTeamName") or event.get("home_team") or event.get("homeName")
  s2 = event.get("awayTeamName") or event.get("away_team") or event.get("awayName")
  if s1 and s2:
    return str(s1), str(s2)
  competitors = event.get("competitors")
  if isinstance(competitors, list) and len(competitors) >= 2:
    c1 = competitors[0].get("name") if isinstance(competitors[0], dict) else str(competitors[0])
    c2 = competitors[1].get("name") if isinstance(competitors[1], dict) else str(competitors[1])
    return c1, c2
  return None, None

def fetch_all_sportybet_tennis(max_pages: int = 10) -> list[dict]:
  parsed_matches = []
  page = 1
  with httpx.Client(headers=SPORTYBET_HEADERS, timeout=15.0) as client:
    while page <= max_pages:
      url = SPORTYBET_BASE_URL.format(page=page)
      try:
        res = client.get(url)
        if res.status_code != 200:
          break
        payload = res.json()
        data = payload.get("data") or {}
        tournaments = data.get("tournaments") or []
        total_num = int(data.get("totalNum") or 0)
        if not tournaments:
          break
        page_events_count = 0
        for tournament in tournaments:
          for event in tournament.get("events") or []:
            page_events_count += 1
            try:
              if event.get("banned"):
                continue
              s1, s2 = extract_sportybet_sides(event)
              if not s1 or not s2:
                continue
              market = next(
                  (m for m in (event.get("markets") or []) if str(m.get("id")) == "186" and not m.get("banned")),
                  None,
              )
              if not market:
                continue
              outcomes = market.get("outcomes") or []
              home_out = next((o for o in outcomes if str(o.get("id")) == "4" and o.get("isActive") == 1), None)
              away_out = next((o for o in outcomes if str(o.get("id")) == "5" and o.get("isActive") == 1), None)
              if not home_out or not away_out:
                continue
              o1 = float(home_out.get("odds") or 0.0)
              o2 = float(away_out.get("odds") or 0.0)
              if o1 > 1.0 and o2 > 1.0:
                parsed_matches.append({
                    "bookie": "SportyBet", "tournament": tournament.get("name", ""),
                    "match": f"{s1} vs {s2}", "side_1": s1, "side_2": s2, "odds_1": o1, "odds_2": o2,
                })
            except (KeyError, ValueError, TypeError):
              continue
        if page_events_count == 0 or (total_num and page * 100 >= total_num):
          break
        page += 1
        time.sleep(0.3)
      except Exception as err:
        print(f"[!] Error fetching SportyBet page {page}: {err}")
        break
  return parsed_matches

def check_arbitrage(
    betika_list: list[dict], sporty_list: list[dict]
) -> list[dict]:
  arbs_found = []
  for b in betika_list:
    best_match_s = None
    best_score = 0.0
    best_swapped = False
    for s in sporty_list:
      is_match, sides_swapped, confidence = match_tennis_events(b, s)
      if not is_match:
        continue
      if confidence > best_score:
        best_score = confidence
        best_match_s = s
        best_swapped = sides_swapped
    if not best_match_s or best_score < 0.65:
      continue

    if best_swapped:
      # SportyBet sides are swapped relative to Betika:
      #   Betika side_1 == SportyBet side_2, Betika side_2 == SportyBet side_1
      combos = [
          (
              b["side_1"], b["odds_1"], "Betika",
              best_match_s["side_1"], best_match_s["odds_1"], "SportyBet",
          ),
          (
              b["side_2"], b["odds_2"], "Betika",
              best_match_s["side_2"], best_match_s["odds_2"], "SportyBet",
          ),
      ]
    else:
      combos = [
          (
              b["side_1"], b["odds_1"], "Betika",
              best_match_s["side_2"], best_match_s["odds_2"], "SportyBet",
          ),
          (
              best_match_s["side_1"], best_match_s["odds_1"], "SportyBet",
              b["side_2"], b["odds_2"], "Betika",
          ),
      ]
    for p1_name, o1, b1_name, p2_name, o2, b2_name in combos:
      implied_probability = (1.0 / o1) + (1.0 / o2)
      if implied_probability < 1.0:
        margin_pct = (1.0 - implied_probability) * 100.0
        if margin_pct >= MIN_PROFIT_MARGIN:
          stake_1 = (TOTAL_BUDGET * (1.0 / o1)) / implied_probability
          stake_2 = (TOTAL_BUDGET * (1.0 / o2)) / implied_probability
          payout = stake_1 * o1
          net_profit = payout - TOTAL_BUDGET
          arbs_found.append({
              "match": f"{b['side_1']} vs {b['side_2']}",
              "match_score": round(best_score, 2),
              "margin_pct": round(margin_pct, 2),
              "leg_1": f"Bet '{p1_name}' @ {o1} on {b1_name} -> Stake: KES {stake_1:.2f}",
              "leg_2": f"Bet '{p2_name}' @ {o2} on {b2_name} -> Stake: KES {stake_2:.2f}",
              "total_stake": f"KES {TOTAL_BUDGET:.2f}",
              "guaranteed_payout": f"KES {payout:.2f}",
              "net_profit": f"KES {net_profit:.2f}",
          })
  return arbs_found


@dataclass
class FeeConfig:
  # Deposit excise duty (5% under Finance Act 2026)
  deposit_excise_rate: float = 0.05
  # Whether a fresh deposit is required for each leg (False if funding from existing wallet balance)
  charge_deposit_excise_per_arb: bool = False
  # Flat M-Pesa deposit fee per leg in KES (approximate paybill charge; adjust to your band)
  mpesa_deposit_fee_kes: float = 0.0

  # Withholding tax on winnings (20% reintroduced under Finance Act 2026)
  wht_on_winnings_rate: float = 0.20
  # True = WHT applies to net profit (payout - stake); False = WHT applies to gross payout
  wht_on_profit_only: bool = False

  # Additional payout/withdrawal tax rate (e.g., 5% if applied to returned funds)
  payout_tax_rate: float = 0.05


def net_return_multiplier(odds: float, stake: float, cfg: FeeConfig) -> float:
  """Returns the net cash received back for a winning leg of `stake` at `odds`."""
  gross_payout = stake * odds
  profit = max(0.0, gross_payout - stake)

  if cfg.wht_on_profit_only:
    after_wht = stake + profit * (1.0 - cfg.wht_on_winnings_rate)
  else:
    after_wht = gross_payout * (1.0 - cfg.wht_on_winnings_rate)

  after_payout_tax = after_wht * (1.0 - cfg.payout_tax_rate)
  return after_payout_tax


def total_outlay_for_stake(stake: float, cfg: FeeConfig) -> float:
  """Computes total cash required to fund `stake`, including deposit excise & M-Pesa fees."""
  outlay = stake
  if cfg.charge_deposit_excise_per_arb and cfg.deposit_excise_rate < 1.0:
    # To get `stake` into the wallet after excise `e`, you must deposit `stake / (1 - e)`
    outlay = stake / (1.0 - cfg.deposit_excise_rate)
  outlay += cfg.mpesa_deposit_fee_kes
  return outlay


def evaluate_two_way_arb_kenya(
    odds_1: float,
    odds_2: float,
    total_budget: float = 10000.0,
    cfg: FeeConfig = FeeConfig(),
) -> dict | None:
  """Evaluates a 2-way arb after Kenyan taxes and fees.

  Balances stakes so net payout is equal regardless of which leg wins.
  """
  if odds_1 <= 1.0 or odds_2 <= 1.0 or total_budget <= 0:
    return None

  # Effective net return per 1 unit staked on each leg
  r1 = net_return_multiplier(odds_1, 1.0, cfg)
  r2 = net_return_multiplier(odds_2, 1.0, cfg)

  if r1 <= 0 or r2 <= 0:
    return None

  # Equalize net payouts: stake_1 * r1 == stake_2 * r2
  # With stake_1 + stake_2 = total_budget:
  # stake_1 = total_budget * (r2 / (r1 + r2))
  # stake_2 = total_budget * (r1 / (r1 + r2))
  stake_1 = total_budget * (r2 / (r1 + r2))
  stake_2 = total_budget * (r1 / (r1 + r2))

  net_payout_1 = stake_1 * r1
  net_payout_2 = stake_2 * r2
  guaranteed_net_payout = min(net_payout_1, net_payout_2)

  extra_deposit_fees = (
      total_outlay_for_stake(stake_1, cfg)
      - stake_1
      + (total_outlay_for_stake(stake_2, cfg) - stake_2)
  )
  total_cash_used = total_budget + extra_deposit_fees
  net_profit = guaranteed_net_payout - total_cash_used
  net_margin_pct = (
      (net_profit / total_cash_used) * 100.0 if total_cash_used else 0.0
  )

  # Gross (pre-tax) implied sum for comparison
  gross_implied_sum = (1.0 / odds_1) + (1.0 / odds_2)
  gross_margin_pct = (1.0 - gross_implied_sum) * 100.0

  if net_profit <= 0:
    return None

  return {
      "stake_1": round(stake_1, 2),
      "stake_2": round(stake_2, 2),
      "total_cash_used": round(total_cash_used, 2),
      "guaranteed_net_payout": round(guaranteed_net_payout, 2),
      "net_profit": round(net_profit, 2),
      "net_margin_pct": round(net_margin_pct, 2),
      "gross_margin_pct": round(gross_margin_pct, 2),
  }


def main():
  print("=" * 60)
  print("Starting SportyBet vs. Betika Arb Detector")
  print(f"Budget: KES {TOTAL_BUDGET:.2f} | Poll Rate: Every {POLL_INTERVAL}s")
  print("=" * 60)
  try:
    while True:
      timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
      print(f"\n[*] Scanning events at {timestamp}...")
      betika_events = fetch_all_betika_tennis()
      sporty_events = fetch_all_sportybet_tennis()
      print(
          f"    -> Active Tennis Matches Found: Betika={len(betika_events)} |"
          f" SportyBet={len(sporty_events)}"
      )
      arbs = check_arbitrage(betika_events, sporty_events)
      if arbs:
        print(f"\n{len(arbs)} ARBITRAGE OPPORTUNITY(IES) IDENTIFIED!")
        for idx, arb in enumerate(arbs, 1):
          print(f"\n--- ARB #{idx} [{arb['margin_pct']}% Profit Margin] ---")
          print(f" Match: {arb['match']} (Confidence: {arb['match_score']})")
          print(f" {arb['leg_1']}")
          print(f" {arb['leg_2']}")
          print(
              f" Guaranteed Return: {arb['guaranteed_payout']} | Profit:"
              f" {arb['net_profit']}"
          )
          print("-" * 50)
      else:
        print("    -> No arbitrage gaps identified in this cycle.")
      time.sleep(POLL_INTERVAL)
  except KeyboardInterrupt:
    print("\n[!] Scanner stopped by user. Exiting cleanly.")
    sys.exit(0)

if __name__ == "__main__":
  main()