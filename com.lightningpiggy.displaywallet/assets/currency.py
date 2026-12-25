"""Optional, on-demand conversion. Only public BTC price data leaves the device."""
import time

CODES = ("GBP", "EUR", "USD", "HUF", "CNY", "JPY", "CAD", "AUD", "CHF")
_cache = {}


def now():
    return time.time() + (946684800 if time.gmtime(0)[0] == 2000 else 0)


def price(code, data, timestamp):
    quote = data["bitcoin"]
    updated = quote["last_updated_at"]
    value = quote[code.lower()]
    if (code not in CODES or type(updated) is not int or timestamp < 1700000000
            or not 0 <= timestamp - updated <= 600 or type(value) not in (int, float)
            or not 0 < value < 10**12):
        raise ValueError("Invalid or stale price")
    scale = 1 if code == "JPY" else 100
    minor = value * scale if type(value) is int else int(value * scale + 0.5)
    if minor <= 0:
        raise ValueError("Invalid rate")
    return updated, minor


def estimate(sats, code, minor):
    # Round once, in integer minor units, preserving the original sat balance.
    amount = (abs(sats) * minor + 50000000) // 100000000
    sign = "-" if sats < 0 and amount else ""
    text = str(amount) if code == "JPY" else "%d.%02d" % (amount // 100, amount % 100)
    return code + " " + sign + text


def cached(code):
    entry = _cache.get(code)
    if entry and 0 <= now() - entry[0] < 300:
        return entry[1]


async def fetch(code):
    if code not in CODES:
        raise ValueError("Unsupported currency")
    import aiohttp
    import ssl
    url = ("https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies="
           + code.lower() + "&include_last_updated_at=true")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.verify_mode = ssl.CERT_REQUIRED
    with open("apps/com.lightningpiggy.displaywallet/res/isrg-root-x2.der", "rb") as f:
        ctx.load_verify_locations(cadata=f.read())
    async with aiohttp.ClientSession() as session:
        async with session.request("GET", url, ssl=ctx, timeout=6) as response:
            if response.status != 200 or response.url != url:
                raise ValueError("Price unavailable")
            data = await response.json()
    _cache[code] = price(code, data, now())
    return _cache[code][1]
