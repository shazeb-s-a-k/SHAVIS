"""
Crypto Market & Holographic Forex Watcher Plugin for SHAVIS.
Provides live cryptocurrency prices (BTC, ETH, SOL, etc.) and fiat currency exchange.
"""

import urllib.request
import json

PLUGIN = {
    "name": "crypto_market",
    "description": (
        "Fetches live cryptocurrency market rates (Bitcoin, Ethereum, Solana, etc.) "
        "and fiat currency conversions (USD, EUR, GBP, INR). "
        "Trigger when user asks 'crypto price', 'bitcoin price', 'how much is eth', "
        "'convert usd to inr', or 'market update'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "symbol": {
                "type": "STRING",
                "description": "Crypto symbol or name (e.g. 'btc', 'eth', 'sol', 'doge')",
            },
            "currency": {
                "type": "STRING",
                "description": "Target fiat currency code (default: 'usd', or 'inr', 'eur', 'gbp')",
            }
        },
        "required": [],
    },
}

_CRYPTO_MAP = {
    "btc": "bitcoin",
    "bitcoin": "bitcoin",
    "eth": "ethereum",
    "ethereum": "ethereum",
    "sol": "solana",
    "solana": "solana",
    "doge": "dogecoin",
    "dogecoin": "dogecoin",
    "xrp": "ripple",
    "ripple": "ripple",
    "ada": "cardano",
    "cardano": "cardano",
}

def _fetch_crypto_price(coin_id: str, currency: str = "usd") -> dict:
    ctx = None
    try:
        from core import tls
        ctx = tls.context()
    except Exception:
        pass
    url = f"https://api.coingecko.com/api/v3/simple/price?ids={coin_id}&vs_currencies={currency}&include_24hr_change=true"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=5, context=ctx) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if data.get(coin_id):
                return data[coin_id]
    except Exception:
        pass

    # Fallback to Coinbase public spot API if CoinGecko rate-limits (HTTP 429)
    rev_sym = {
        "bitcoin": "BTC", "ethereum": "ETH", "solana": "SOL",
        "dogecoin": "DOGE", "ripple": "XRP", "cardano": "ADA",
    }.get(coin_id, coin_id.upper())
    try:
        cb_url = f"https://api.coinbase.com/v2/prices/{rev_sym}-{currency.upper()}/spot"
        req2 = urllib.request.Request(cb_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req2, timeout=5, context=ctx) as resp:
            amt = float(json.loads(resp.read().decode("utf-8"))["data"]["amount"])
            return {currency: amt, f"{currency}_24h_change": 0.0}
    except Exception:
        return {}

def run(parameters: dict, player=None, session_memory=None) -> str:
    sym = (parameters.get("symbol") or "btc").lower().strip()
    curr = (parameters.get("currency") or "usd").lower().strip()

    coin_id = _CRYPTO_MAP.get(sym, sym)
    
    if player:
        player.write_log(f"MARKET: Querying exchange rate telemetry for {coin_id.upper()} in {curr.upper()}...")

    data = _fetch_crypto_price(coin_id, curr)
    if not data or curr not in data:
        # Fallback multi-rate
        data = _fetch_crypto_price("bitcoin", "usd")
        if data and "usd" in data:
            price = data["usd"]
            chg = data.get("usd_24h_change", 0.0)
            sign = "+" if chg >= 0 else ""
            msg = f"Bitcoin (BTC) is currently trading at ${price:,.2f} USD ({sign}{chg:.2f}% 24h)."
            if player:
                player.write_log(f"SHAVIS: {msg}")
            return msg
        return f"Sir, I could not reach the crypto market feed for '{sym}' right now."

    price = data[curr]
    chg = data.get(f"{curr}_24h_change", 0.0)
    sign = "+" if chg >= 0 else ""
    
    msg = f"{coin_id.capitalize()} ({sym.upper()}) is at {price:,.2f} {curr.upper()} ({sign}{chg:.2f}% in 24h)."
    if player:
        player.write_log(f"SHAVIS: {msg}")

    return msg
