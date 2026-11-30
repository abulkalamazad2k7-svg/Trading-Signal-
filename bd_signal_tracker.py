import json
import os
import time
from datetime import datetime, timedelta, timezone
import requests
from dotenv import load_dotenv

load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), ".env"))

# ================= কনফিগারেশন =================
API_KEY = os.getenv("TWELVE_DATA_API_KEY", "")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

SYMBOLS = ["BTC/USD", "XAU/USD"]
TIMEFRAME = "15min"
MAX_TRADE_MINUTES = (
    120  # একটি সিগন্যাল সর্বোচ্চ কত মিনিট সচল থাকবে (যেমন: ১২০ মিনিট = ২ ঘণ্টা)
)
CHECK_INTERVAL_SECONDS = 60  # প্রতি কত সেকেন্ড পরপর চেক করবে
STATS_FILE = "trade_stats_bd.json"
CYCLE_DAYS = 30

BDT = timezone(timedelta(hours=6))


# ================= সময় ও সেশন ফাংশন (BDT) =================
def now_bdt():
  return datetime.now(BDT)


def get_bd_session(dt):
  hour = dt.hour
  if 6 <= hour < 14:
    return "Asian Session (06:00 - 14:00 BDT)"
  elif 14 <= hour < 19:
    return "London Session (14:00 - 19:00 BDT)"
  elif 19 <= hour < 23:
    return "London-NY Overlap (19:00 - 23:00 BDT)"
  elif hour >= 23 or hour < 3:
    return "New York Session (23:00 - 03:00 BDT)"
  else:
    return "Off-Peak / Low Liquidity (03:00 - 06:00 BDT)"


# ================= হিসাব সংরক্ষণের ফাংশন =================
def load_stats():
  if not os.path.exists(STATS_FILE):
    stats = {
        "total_signals": 0,
        "wins": 0,
        "losses": 0,
        "expired": 0,
        "active_trades": [],
        "history": [],
        "cycle_started_at": now_bdt().isoformat(),
    }
    save_stats(stats)
    return stats

  with open(STATS_FILE, "r", encoding="utf-8") as f:
    stats = json.load(f)

  if "cycle_started_at" not in stats:
    stats["cycle_started_at"] = now_bdt().isoformat()
    save_stats(stats)

  return stats


def save_stats(stats):
  with open(STATS_FILE, "w", encoding="utf-8") as f:
    json.dump(stats, f, indent=4, ensure_ascii=False)


def reset_stats_cycle(stats):
  stats["total_signals"] = 0
  stats["wins"] = 0
  stats["losses"] = 0
  stats["expired"] = 0
  stats["history"] = []
  stats["cycle_started_at"] = now_bdt().isoformat()
  save_stats(stats)


# ================= টেলিগ্রাম মেসেজ পাঠানো =================
def send_telegram(message):
  if not TELEGRAM_TOKEN or not CHAT_ID:
    print("[Telegram Error] Token বা Chat ID নেই।")
    return False

  url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
  payload = {"chat_id": CHAT_ID, "text": message, "parse_mode": "Markdown"}

  try:
    response = requests.post(url, json=payload, timeout=10)
    response.raise_for_status()
    result = response.json()

    if result.get("ok"):
      return True

    print(f"[Telegram Error] {result}")
  except Exception as e:
    print(f"[Telegram Error] {e}")

  return False


# ================= মার্কেট ডাটা সংগ্রহ =================
def get_market_data(symbol):
  if not API_KEY:
    print("[Warning] API_KEY সেট করা হয়নি।")
    return None
  url = f"https://api.twelvedata.com/time_series?symbol={symbol}&interval={TIMEFRAME}&outputsize=50&apikey={API_KEY}"
  try:
    res = requests.get(url, timeout=10).json()
    if "values" in res:
      return res["values"]
    else:
      print(f"[API Response Warning - {symbol}] {res}")
  except Exception as e:
    print(f"[API Error - {symbol}] {e}")
  return None


# ================= সিগন্যাল বিশ্লেষণ =================
def analyze_market(candles):
  closes = [float(c["close"]) for c in candles][::-1]
  highs = [float(c["high"]) for c in candles][::-1]
  lows = [float(c["low"]) for c in candles][::-1]

  if len(closes) < 22:
    return None, closes[-1], 0.0, 0.0

  ema9 = sum(closes[-9:]) / 9
  ema21 = sum(closes[-21:]) / 21

  tr_list = [highs[i] - lows[i] for i in range(-14, 0)]
  atr = sum(tr_list) / len(tr_list)

  current_price = closes[-1]
  prev_price = closes[-2]

  if ema9 > ema21 and prev_price <= ema9 and current_price > ema9:
    sl = round(current_price - (atr * 1.5), 2)
    tp = round(current_price + (atr * 3.0), 2)
    return "BUY", current_price, sl, tp

  elif ema9 < ema21 and prev_price >= ema9 and current_price < ema9:
    sl = round(current_price + (atr * 1.5), 2)
    tp = round(current_price - (atr * 3.0), 2)
    return "SELL", current_price, sl, tp

  return None, current_price, 0.0, 0.0


# ================= স্কোরবোর্ড ফরম্যাট =================
def format_scoreboard(stats, active_count):
  completed = stats["wins"] + stats["losses"]
  win_rate = (stats["wins"] / completed * 100) if completed > 0 else 0.0
  return (
      f"📊 *সর্বমোট হিসাব (BDT):*\n"
      f"• মোট সিগন্যাল দেওয়া হয়েছে: *{stats['total_signals']} টি*\n"
      f"• মোট উইন (Win): *{stats['wins']} টি* ✅\n"
      f"• মোট লস (Loss): *{stats['losses']} টি* ❌\n"
      f"• সময় শেষ (Expired): *{stats['expired']} টি* ⏱️\n"
      f"• বর্তমানে সচল ট্রেড: *{active_count} টি* ⏳\n"
      f"• উইন রেট: *{win_rate:.1f}%*"
  )


# ================= চলমান ট্রেড চেক (TP / SL / সময়সীমা) =================
def check_active_trades(symbol, current_price, stats):
  current_dt = now_bdt()
  remaining_trades = []
  updated = False

  for trade in stats["active_trades"]:
    if trade["symbol"] != symbol:
      remaining_trades.append(trade)
      continue

    open_dt = datetime.fromisoformat(trade["open_time_iso"])
    elapsed_minutes = int((current_dt - open_dt).total_seconds() // 60)

    result = None
    if trade["type"] == "BUY":
      if current_price >= trade["tp"]:
        result = "WIN"
      elif current_price <= trade["sl"]:
        result = "LOSS"
    elif trade["type"] == "SELL":
      if current_price <= trade["tp"]:
        result = "WIN"
      elif current_price >= trade["sl"]:
        result = "LOSS"

    if not result and elapsed_minutes >= trade["max_minutes"]:
      result = "EXPIRED"

    if result:
      updated = True
      if result == "WIN":
        stats["wins"] += 1
        badge = "WIN ✅"
      elif result == "LOSS":
        stats["losses"] += 1
        badge = "LOSS ❌"
      else:
        stats["expired"] += 1
        badge = f"EXPIRED ({trade['max_minutes']} মিনিট পূর্ণ) ⏱️"

      close_str = current_dt.strftime("%Y-%m-%d %I:%M:%S %p BDT")
      trade["status"] = result
      trade["close_price"] = current_price
      trade["close_time_bdt"] = close_str
      trade["elapsed_minutes"] = elapsed_minutes
      stats["history"].append(trade)

      msg = (
          f"🔔 *ট্রেড রেজাল্ট: {badge}*\n"
          f"━━━━━━━━━━━━━━━━━━\n"
          f"📌 পেয়ার: `{symbol}` ({trade['type']})\n"
          f"🎯 এন্ট্রি: `{trade['entry']}` | ক্লোজ: `{current_price}`\n"
          f"🕒 ওপেন (BDT): `{trade['open_time_bdt']}`\n"
          f"🕓 ক্লোজ (BDT): `{close_str}`\n"
          f"⏳ ট্রেড চলেছে: *{elapsed_minutes} মিনিট* (সর্বোচ্চ সীমা:"
          f" {trade['max_minutes']} মিনিট)\n"
          f"━━━━━━━━━━━━━━━━━━\n"
          f"{format_scoreboard(stats, len(stats['active_trades']) - 1)}"
      )
      print("\n" + msg + "\n")
      send_telegram(msg)
    else:
      remaining_trades.append(trade)

  stats["active_trades"] = remaining_trades
  if updated:
    save_stats(stats)


# ================= মেইন লুপ =================
def main():
  start_dt = now_bdt()
  print(
      "🚀 BD ট্রেডিং সিগন্যাল ও লস-লাভ ট্র্যাকার চালু হয়েছে\n"
      f"🕒 শুরু (BDT): {start_dt.strftime('%Y-%m-%d %I:%M:%S %p BDT')}\n"
      f"🌍 সেশন: {get_bd_session(start_dt)}\n"
      f"⏱️ প্রতিটি ট্রেডের সর্বোচ্চ মেয়াদ: {MAX_TRADE_MINUTES} মিনিট\n"
      "--------------------------------------------------"
  )

  while True:
    stats = load_stats()
    now = now_bdt()
    heartbeat_bucket = now.strftime("%Y-%m-%d-%H-") + str(now.minute // 5)
    signal_sent_this_run = False
    api_ok = True
    api_failed_symbols = []


    cycle_start = datetime.fromisoformat(stats["cycle_started_at"])
    cycle_expired = now_bdt() >= cycle_start + timedelta(days=CYCLE_DAYS)

    if cycle_expired and not stats["active_trades"]:
      reset_stats_cycle(stats)
      cycle_expired = False

    for symbol in SYMBOLS:
      candles = get_market_data(symbol)
      if not candles:
        api_ok = False
        api_failed_symbols.append(symbol)
        continue

      signal, price, sl, tp = analyze_market(candles)

      # ১. আগে সচল ট্রেডের TP, SL এবং নির্ধারিত মিনিট শেষ হয়েছে কি না চেক করুন
      check_active_trades(symbol, price, stats)

      # ২. নতুন সিগন্যাল তৈরি হলে বাংলাদেশ সময় ও মেয়াদসহ সংরক্ষণ করুন
      has_active = any(t["symbol"] == symbol for t in stats["active_trades"])
      if signal and not has_active and not cycle_expired:
        open_dt = now_bdt()
        expire_dt = open_dt + timedelta(minutes=MAX_TRADE_MINUTES)
        open_str = open_dt.strftime("%Y-%m-%d %I:%M:%S %p BDT")
        expire_str = expire_dt.strftime("%I:%M:%S %p BDT")
        session_str = get_bd_session(open_dt)

        stats["total_signals"] += 1
        new_trade = {
            "id": stats["total_signals"],
            "symbol": symbol,
            "type": signal,
            "entry": price,
            "sl": sl,
            "tp": tp,
            "max_minutes": MAX_TRADE_MINUTES,
            "session_bdt": session_str,
            "open_time_bdt": open_str,
            "expire_time_bdt": expire_str,
            "open_time_iso": open_dt.isoformat(),
        }
        stats["active_trades"].append(new_trade)
        save_stats(stats)

        msg = (
            f"🚨 *নতুন সিগন্যাল #{stats['total_signals']}*\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"📈 পেয়ার: `{symbol}` ({TIMEFRAME})\n"
            f"⚡ অ্যাকশন: *{signal}*\n"
            f"💰 এন্ট্রি: `{price}`\n"
            f"🛑 স্টপ লস (SL): `{sl}`\n"
            f"🎯 টেক প্রফিট (TP): `{tp}`\n"
            f"🕒 সময় (BDT): `{open_str}`\n"
            f"🌍 সেশন: `{session_str}`\n"
            f"⏳ মেয়াদ: *০ থেকে {MAX_TRADE_MINUTES} মিনিট* (শেষ হবে"
            f" `{expire_str}`)\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"{format_scoreboard(stats, len(stats['active_trades']))}"
        )
        print("\n" + msg + "\n")
        signal_sent_this_run = True
        if send_telegram(msg):
          stats["last_signal_bucket"] = heartbeat_bucket
          save_stats(stats)

    # প্রতি ৫ মিনিটের Bucket-এ Signal না থাকলে Status পাঠান
    if (
        not signal_sent_this_run
        and stats.get("last_signal_bucket") != heartbeat_bucket
        and stats.get("last_status_bucket") != heartbeat_bucket
    ):
      if api_ok:
        status_msg = (
            "✅ *BD Trading Bot সচল আছে*\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "এই ৫ মিনিটে কোনো নতুন ট্রেড সিগন্যাল পাওয়া যায়নি।\n"
            "Twelve Data API থেকে প্রয়োজনীয় মার্কেট ডেটা পাওয়া গেছে।\n"
            "চিন্তা করবেন না, পরবর্তী ৫ মিনিটেও পরীক্ষা চলবে।\n"
            "━━━━━━━━━━━━━━━━━━"
        )
      else:
        failed = ", ".join(api_failed_symbols)
        status_msg = (
            "⚠️ *BD Trading Bot API সতর্কতা*\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"এই Symbol-গুলোর ডেটা পাওয়া যায়নি: {failed}\n"
            "তাই Bot-এর সম্পূর্ণ কার্যক্রম নিশ্চিত করা যাচ্ছে না।\n"
            "পরবর্তী রানেও আবার পরীক্ষা হবে।"
        )

      if send_telegram(status_msg):
        stats["last_status_bucket"] = heartbeat_bucket
        save_stats(stats)

    if cycle_expired and not stats["active_trades"]:
      reset_stats_cycle(stats)

    if os.getenv("GITHUB_ACTIONS") == "true":
      break
    time.sleep(CHECK_INTERVAL_SECONDS)


if __name__ == "__main__":
  main()

