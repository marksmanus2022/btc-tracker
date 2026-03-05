#!/usr/bin/env python3
"""
Bitcoin Price Tracker
Fetches live BTC data from CoinGecko, sends HTML email report.
Alerts if 24h move exceeds ALERT_THRESHOLD_PCT.
"""

import os
import re
import smtplib
import requests
import feedparser
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime, timezone, timedelta

# ── CONFIG ────────────────────────────────────────────────────────────────────
GMAIL_USER         = os.environ["GMAIL_USER"]
GMAIL_APP_PASSWORD = os.environ["GMAIL_APP_PASSWORD"]
RECIPIENT          = "marksman.us2022@gmail.com"

ALERT_THRESHOLD_PCT = 5.0   # email subject flagged if |24h change| >= this

COINGECKO_URL = (
    "https://api.coingecko.com/api/v3/coins/bitcoin"
    "?localization=false&tickers=false&market_data=true"
    "&community_data=false&developer_data=false"
)

NEWS_FEEDS = [
    {"name": "CoinDesk",      "url": "https://feeds.feedburner.com/CoinDesk"},
    {"name": "CoinTelegraph", "url": "https://cointelegraph.com/rss"},
    {"name": "Bitcoin Mag",   "url": "https://bitcoinmagazine.com/.rss/full/"},
]
NEWS_KEYWORDS = ["bitcoin", "btc", "crypto", "cryptocurrency", "blockchain",
                 "fed", "inflation", "etf", "halving", "sec", "regulation"]

# ── DATA FETCH ────────────────────────────────────────────────────────────────
def fetch_btc() -> dict:
    resp = requests.get(
        COINGECKO_URL,
        timeout=30,
        headers={"accept": "application/json"},
    )
    resp.raise_for_status()
    md = resp.json()["market_data"]

    return {
        "price_eur":      md["current_price"]["eur"],
        "price_usd":      md["current_price"]["usd"],
        "change_24h":     md["price_change_percentage_24h"] or 0.0,
        "change_7d":      md["price_change_percentage_7d"]  or 0.0,
        "change_30d":     md["price_change_percentage_30d"] or 0.0,
        "high_24h":       md["high_24h"]["eur"],
        "low_24h":        md["low_24h"]["eur"],
        "market_cap":     md["market_cap"]["eur"],
        "volume_24h":     md["total_volume"]["eur"],
        "ath_eur":        md["ath"]["eur"],
        "ath_change_pct": md["ath_change_percentage"]["eur"] or 0.0,
    }

# ── NEWS FETCH ───────────────────────────────────────────────────────────────
def fetch_news(max_per_feed: int = 3) -> list:
    """Fetch today's Bitcoin-related headlines from crypto RSS feeds."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    articles = []

    for feed_info in NEWS_FEEDS:
        try:
            feed = feedparser.parse(feed_info["url"])
            count = 0
            for entry in feed.entries:
                if count >= max_per_feed:
                    break

                title   = entry.get("title", "").strip()
                summary = re.sub(r"<[^>]+>", "", entry.get("summary", "")).strip()
                link    = entry.get("link", "")

                # Check relevance
                text_lower = (title + " " + summary).lower()
                if not any(kw in text_lower for kw in NEWS_KEYWORDS):
                    continue

                # Check recency
                published = None
                if hasattr(entry, "published_parsed") and entry.published_parsed:
                    import time
                    published = datetime.fromtimestamp(
                        time.mktime(entry.published_parsed), tz=timezone.utc
                    )
                if published and published < cutoff:
                    continue

                time_str = published.strftime("%d %b %H:%M UTC") if published else "Recent"

                articles.append({
                    "title":   title,
                    "summary": summary[:180] + ("…" if len(summary) > 180 else ""),
                    "source":  feed_info["name"],
                    "link":    link,
                    "time":    time_str,
                })
                count += 1

        except Exception as e:
            print(f"  [NEWS] Could not fetch {feed_info['name']}: {e}")

    return articles[:8]

# ── EMAIL HTML ────────────────────────────────────────────────────────────────
def _fmt_eur(n: float) -> str:
    if n >= 1_000_000_000:
        return f"€{n/1_000_000_000:.2f}B"
    if n >= 1_000_000:
        return f"€{n/1_000_000:.2f}M"
    return f"€{n:,.0f}"

def _change_style(pct: float) -> tuple[str, str]:
    """Returns (color, arrow symbol) for a percentage change."""
    if pct >= 0:
        return "#16a34a", "▲"   # green
    return "#dc2626", "▼"       # red

def _build_news_html(news: list, CARD: str, GOLD: str) -> str:
    if not news:
        return f"""
        <div style="padding:16px 16px 0;">
          <div style="background:{CARD};border-radius:12px;max-width:680px;margin:0 auto;
                      padding:20px 24px;text-align:center;">
            <p style="margin:0;color:#555;font-size:13px;">No news headlines found for the last 24h.</p>
          </div>
        </div>"""

    items_html = ""
    for a in news:
        items_html += f"""
        <div style="border-bottom:1px solid #2a2a40;padding:14px 0;">
          <a href="{a['link']}" style="text-decoration:none;">
            <p style="margin:0 0 4px;font-size:14px;font-weight:600;color:#e2e8f0;line-height:1.4;">{a['title']}</p>
          </a>
          <p style="margin:0 0 6px;font-size:12px;color:#666;line-height:1.5;">{a['summary']}</p>
          <span style="font-size:11px;color:{GOLD};font-weight:600;">{a['source']}</span>
          <span style="font-size:11px;color:#444;margin-left:8px;">{a['time']}</span>
        </div>"""

    return f"""
    <div style="padding:16px 16px 0;">
      <div style="background:{CARD};border-radius:12px;max-width:680px;margin:0 auto;padding:20px 24px;">
        <p style="margin:0 0 16px;font-size:13px;color:#888;text-transform:uppercase;
                  letter-spacing:1px;font-weight:600;">&#128240; Why is BTC moving? Today's headlines</p>
        {items_html}
      </div>
    </div>"""

def build_html(d: dict, news: list = None) -> str:
    now_str   = datetime.utcnow().strftime("%A, %d %B %Y at %H:%M UTC")
    is_alert  = abs(d["change_24h"]) >= ALERT_THRESHOLD_PCT
    alert_tag = "🚨 BIG MOVE — " if is_alert else ""

    PRIMARY = "#1a1a2e"
    GOLD    = "#f7931a"   # Bitcoin orange
    BG      = "#0f0f1a"
    CARD    = "#1e1e30"

    def pct_badge(pct: float, label: str) -> str:
        color, arrow = _change_style(pct)
        sign = "+" if pct >= 0 else ""
        return f"""
        <td style="background:{CARD};border-radius:12px;padding:16px 20px;text-align:center;width:30%;">
          <p style="margin:0 0 6px;font-size:11px;color:#888;text-transform:uppercase;letter-spacing:1px;">{label}</p>
          <p style="margin:0;font-size:22px;font-weight:800;color:{color};">{arrow} {sign}{pct:.2f}%</p>
        </td>"""

    c24_color, c24_arrow = _change_style(d["change_24h"])
    sign24 = "+" if d["change_24h"] >= 0 else ""

    alert_banner = ""
    if is_alert:
        alert_banner = f"""
        <div style="background:#7c2d12;border:2px solid #f97316;border-radius:12px;
                    max-width:680px;margin:0 auto 24px;padding:14px 24px;text-align:center;">
          <p style="margin:0;font-size:15px;color:#fed7aa;font-weight:700;">
            &#128680; BIG MOVE ALERT: BTC moved <strong>{sign24}{d['change_24h']:.2f}%</strong> in the last 24 hours!
          </p>
        </div>"""

    return f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>BTC Price Tracker</title>
</head>
<body style="margin:0;padding:0;background:{BG};font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;">

  <!-- Hero -->
  <div style="background:linear-gradient(135deg,{PRIMARY},#16213e);padding:40px 20px;text-align:center;">
    <p style="margin:0 0 8px;font-size:36px;">&#x20BF;</p>
    <h1 style="margin:0;color:#fff;font-size:28px;font-weight:800;">Bitcoin Tracker</h1>
    <p style="margin:8px 0 0;color:#888;font-size:13px;">{now_str}</p>
  </div>

  <!-- Price card -->
  <div style="padding:28px 16px 0;">
    <div style="background:{CARD};border-radius:16px;max-width:680px;margin:0 auto;
                padding:28px 24px;text-align:center;border-top:4px solid {GOLD};
                box-shadow:0 4px 24px rgba(0,0,0,0.4);">
      <p style="margin:0 0 4px;font-size:13px;color:#888;text-transform:uppercase;letter-spacing:1px;">Current Price</p>
      <p style="margin:0;font-size:52px;font-weight:900;color:#fff;">&euro;{d['price_eur']:,.0f}</p>
      <p style="margin:4px 0 0;font-size:18px;color:#aaa;">${d['price_usd']:,.0f} USD</p>
      <p style="margin:12px 0 0;font-size:20px;font-weight:700;color:{c24_color};">
        {c24_arrow} {sign24}{d['change_24h']:.2f}% today
      </p>
    </div>
  </div>

  <!-- Alert banner -->
  <div style="padding:20px 16px 0;">{alert_banner}</div>

  <!-- % Change grid -->
  <div style="padding:20px 16px 0;">
    <table width="100%" cellpadding="0" cellspacing="12" style="max-width:680px;margin:0 auto;">
      <tr>
        {pct_badge(d['change_24h'], '24h Change')}
        {pct_badge(d['change_7d'],  '7d Change')}
        {pct_badge(d['change_30d'], '30d Change')}
      </tr>
    </table>
  </div>

  <!-- 24h Range -->
  <div style="padding:16px 16px 0;">
    <div style="background:{CARD};border-radius:12px;max-width:680px;margin:0 auto;padding:18px 24px;">
      <p style="margin:0 0 12px;font-size:11px;color:#888;text-transform:uppercase;letter-spacing:1px;">24h Range</p>
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <div>
          <p style="margin:0;font-size:11px;color:#888;">Low</p>
          <p style="margin:4px 0 0;font-size:18px;font-weight:700;color:#dc2626;">&euro;{d['low_24h']:,.0f}</p>
        </div>
        <div style="flex:1;height:4px;background:#2d2d44;margin:0 16px;border-radius:2px;position:relative;">
          <div style="position:absolute;top:-4px;left:50%;width:12px;height:12px;
                      background:{GOLD};border-radius:50%;transform:translateX(-50%);"></div>
        </div>
        <div style="text-align:right;">
          <p style="margin:0;font-size:11px;color:#888;">High</p>
          <p style="margin:4px 0 0;font-size:18px;font-weight:700;color:#16a34a;">&euro;{d['high_24h']:,.0f}</p>
        </div>
      </div>
    </div>
  </div>

  <!-- Market stats -->
  <div style="padding:16px 16px 0;">
    <table width="100%" cellpadding="0" cellspacing="12" style="max-width:680px;margin:0 auto;">
      <tr>
        <td style="background:{CARD};border-radius:12px;padding:16px 20px;width:33%;">
          <p style="margin:0 0 4px;font-size:11px;color:#888;text-transform:uppercase;letter-spacing:1px;">Market Cap</p>
          <p style="margin:0;font-size:16px;font-weight:700;color:#fff;">{_fmt_eur(d['market_cap'])}</p>
        </td>
        <td style="background:{CARD};border-radius:12px;padding:16px 20px;width:33%;">
          <p style="margin:0 0 4px;font-size:11px;color:#888;text-transform:uppercase;letter-spacing:1px;">24h Volume</p>
          <p style="margin:0;font-size:16px;font-weight:700;color:#fff;">{_fmt_eur(d['volume_24h'])}</p>
        </td>
        <td style="background:{CARD};border-radius:12px;padding:16px 20px;width:33%;">
          <p style="margin:0 0 4px;font-size:11px;color:#888;text-transform:uppercase;letter-spacing:1px;">From ATH</p>
          <p style="margin:0;font-size:16px;font-weight:700;color:#dc2626;">{d['ath_change_pct']:.1f}%</p>
          <p style="margin:2px 0 0;font-size:11px;color:#555;">ATH: &euro;{d['ath_eur']:,.0f}</p>
        </td>
      </tr>
    </table>
  </div>

  <!-- News Section -->
  {_build_news_html(news or [], CARD, GOLD)}

  <!-- Footer -->
  <div style="text-align:center;padding:28px 20px;color:#444;font-size:12px;">
    <p style="margin:0;">Data from CoinGecko. Not financial advice.</p>
    <p style="margin:4px 0 0;">Tracker runs every 4 hours automatically.</p>
  </div>

</body>
</html>"""

# ── EMAIL SEND ────────────────────────────────────────────────────────────────
def send_email(html: str, d: dict):
    is_alert = abs(d["change_24h"]) >= ALERT_THRESHOLD_PCT
    sign     = "+" if d["change_24h"] >= 0 else ""
    arrow    = "▲" if d["change_24h"] >= 0 else "▼"
    alert_tag = "🚨 ALERT " if is_alert else ""

    subject = (
        f"{alert_tag}BTC €{d['price_eur']:,.0f} | "
        f"{arrow} {sign}{d['change_24h']:.2f}% (24h) | "
        f"{datetime.utcnow().strftime('%d %b %H:%M')} UTC"
    )

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"]    = GMAIL_USER
    msg["To"]      = RECIPIENT

    plain = (
        f"Bitcoin Tracker — {datetime.utcnow()}\n\n"
        f"Price:     €{d['price_eur']:,.0f} / ${d['price_usd']:,.0f}\n"
        f"24h:       {sign}{d['change_24h']:.2f}%\n"
        f"7d:        {'+' if d['change_7d']>=0 else ''}{d['change_7d']:.2f}%\n"
        f"30d:       {'+' if d['change_30d']>=0 else ''}{d['change_30d']:.2f}%\n"
        f"24h High:  €{d['high_24h']:,.0f}\n"
        f"24h Low:   €{d['low_24h']:,.0f}\n"
        f"Mkt Cap:   {_fmt_eur(d['market_cap'])}\n"
        f"Volume:    {_fmt_eur(d['volume_24h'])}\n"
    )

    msg.attach(MIMEText(plain, "plain"))
    msg.attach(MIMEText(html, "html"))

    print(f"  Sending email: {subject}")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(GMAIL_USER, GMAIL_APP_PASSWORD)
        server.sendmail(GMAIL_USER, RECIPIENT, msg.as_string())
    print("  Email sent.")

# ── MAIN ──────────────────────────────────────────────────────────────────────
def main():
    print(f"Bitcoin Tracker — {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}")

    print("Fetching BTC price...")
    data = fetch_btc()
    print(f"  Price: €{data['price_eur']:,.0f} | 24h: {data['change_24h']:+.2f}%")

    print("Fetching news headlines...")
    news = fetch_news()
    print(f"  Found {len(news)} relevant articles")

    html = build_html(data, news=news)
    send_email(html, data)
    print("Done!")

if __name__ == "__main__":
    main()
