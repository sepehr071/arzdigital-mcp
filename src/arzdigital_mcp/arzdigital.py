"""Public ArzDigital market tables and USD history."""

import math
from datetime import datetime, timezone
from typing import Annotated, Literal
from urllib.parse import quote

from pydantic import Field

from .http import SITE, ApiError, fetch
from .registry import tool

Page = Annotated[int, Field(ge=1, le=500, description="Rank page, e.g. 1 for the top 50, 2 for ranks 51 to 100.")]
Limit = Annotated[int, Field(ge=1, le=20)]
Samples = Annotated[
    int, Field(ge=2, le=50, description="Maximum number of evenly sampled observations, including the endpoints.")
]


COINS = "https://lake.arzdigital.com/web/api/v1/pub/coins"
PERSIAN = str.maketrans("كيى", "کیی", "\u200cـ")


def search_key(text):
    return "".join((text or "").translate(PERSIAN).casefold().split())


def asset(row, currency=None):
    if not isinstance(row, dict) or type(row.get("id")) is not int or not row.get("symbol"):
        raise ApiError("ArzDigital returned a malformed coin record.")
    slug = row.get("slug")
    if not isinstance(slug, str) or not slug or slug in {".", ".."} or any(c in slug for c in "/\\%?#"):
        raise ApiError("ArzDigital returned an invalid coin slug.")
    currency = currency or ("toman" if row.get("is_stable") else "usd")
    prefix = "price_change_percent_irt_" if currency == "toman" else "price_change_percent_"
    amounts = {
        "usd": row.get("usd"),
        "toman": row.get("toman"),
        "market_cap_usd": row.get("market_cap"),
        "volume_24h_usd": row.get("volume"),
        **{f"change_{period}_pct": row.get(prefix + period) for period in ("24h", "7d", "30d")},
    }
    for key, value in amounts.items():
        if value is not None and (
            type(value) not in (int, float) or not math.isfinite(value) or value < 0 and not key.startswith("change_")
        ):
            raise ApiError("Invalid ArzDigital market amount.")
    return {
        "rank": row.get("rank"),
        "asset_id": row["id"],
        "slug": slug,
        "symbol": row["symbol"],
        "name": row.get("name"),
        "persian": row.get("fa_name"),
        "change_currency": currency,
        **amounts,
        "updated_at": row.get("last_updated_at"),
        "url": f"{SITE}/coins/{quote(slug, safe='')}/",
    }


async def coins(offset, limit, currency=None, **filters):
    data = await fetch(COINS, {"offset": offset, "limit": limit, **filters})
    if not isinstance(data, dict) or data.get("status") != "success" or not isinstance(data.get("data"), list):
        raise ApiError("ArzDigital did not return a coin list.")
    total = (data.get("meta") or {}).get("count")
    if type(total) is not int or total < 0 or len(data["data"]) > limit:
        raise ApiError("Unexpected ArzDigital result count.")
    rows = [asset(x, currency) for x in data["data"]]
    if any(row[key] != value for row in rows for key, value in filters.items()):
        raise ApiError("ArzDigital returned results for a different filter.")
    return total, rows


@tool("Exact coin lookup across ArzDigital")
async def azd_lookup(
    query: Annotated[
        str,
        Field(min_length=1, max_length=100, description="Case-sensitive symbol or slug, e.g. BTC, USDe or bitcoin."),
    ],
    by: Literal["symbol", "slug"] = "symbol",
    limit: Limit = 8,
    offset: Annotated[int, Field(ge=0, le=10000)] = 0,
):
    """Look up an exact ticker or slug across all ranks. Check names and IDs because tickers are shared."""
    if not query.strip():
        raise ApiError("Enter a non-empty symbol or slug.")
    total, rows = await coins(offset, limit, **{by: query.strip()})
    return {"total": total, "assets": rows}


@tool("ArzDigital ranked coins and prices")
async def azd_market(
    page: Page = 1,
    query: Annotated[
        str, Field(max_length=80, description="Filter the selected page by ticker or name, e.g. ETH or اتریوم.")
    ] = "",
    limit: Limit = 10,
    offset: Annotated[int, Field(ge=0, le=49)] = 0,
):
    """Browse one rank page or find a coin within it, including USD and Toman prices and signed returns."""
    key = search_key(query)
    total, ranked = await coins((page - 1) * 50, 50)
    rows = [r for r in ranked if any(key in search_key(r[k]) for k in ("symbol", "name", "persian"))]
    if key:
        rows.sort(key=lambda r: search_key(r["symbol"]) != key)
    return {"page": page, "catalog_total": total, "matches": len(rows), "assets": rows[offset : offset + limit]}


@tool("Largest price changes on a rank page")
async def azd_movers(
    page: Page = 1,
    period: Literal["24h", "7d", "30d"] = "24h",
    currency: Literal["usd", "toman"] = "usd",
    direction: Literal["gainers", "losers"] = "gainers",
    limit: Limit = 5,
):
    """Rank gainers or losers within one page using only changes reported in the requested currency."""
    key = f"change_{period}_pct"
    rows = []
    _, ranked = await coins((page - 1) * 50, 50, currency)
    for r in ranked:
        change = r[key]
        if change is not None and (change > 0 if direction == "gainers" else change < 0):
            rows.append(r)
    rows.sort(key=lambda r: r[key], reverse=direction == "gainers")
    return {"page": page, "currency": currency, "period": period, "assets": rows[:limit]}


def chart(data, samples):
    if not isinstance(data, dict):
        raise ApiError("ArzDigital did not return a chart.")
    raw = data.get("data")
    if data.get("status") != "success" or not isinstance(raw, list) or not raw:
        raise ApiError("No ArzDigital history for that selection.")
    values = []
    for point in raw:
        if (
            not isinstance(point, list)
            or len(point) < 2
            or type(point[0]) is not int
            or not 0 <= point[0] < 253402300800000
            or type(point[1]) not in (int, float)
            or not math.isfinite(point[1])
            or point[1] < 0
        ):
            raise ApiError("Unexpected ArzDigital chart data.")
        if values and values[-1][0] >= point[0]:
            raise ApiError("Chart times are not strictly increasing.")
        values.append((point[0], point[1]))
    count = min(len(values), samples)
    points = []
    for i in range(count):
        ts, price = values[round(i * (len(values) - 1) / max(1, count - 1))]
        points.append({"time_utc": datetime.fromtimestamp(ts / 1000, timezone.utc).isoformat(), "usd": price})
    prices = [v for _, v in values]
    return {"observations": len(values), "low_usd": min(prices), "high_usd": max(prices), "points": points}


@tool("Historical coin prices in USD")
async def azd_history(
    asset_id: Annotated[int, Field(ge=1, le=99999999, description="Asset ID from azd_market, e.g. 1 for BTC.")],
    period: Literal["1d", "7d", "1m", "3m", "1y"] = "1d",
    samples: Samples = 12,
):
    """Sample a coin's USD price chart, with high and low over all returned observations."""
    data = await fetch("https://gw.arzdigital.com/muninn/v1/chart", {"id": asset_id, "range": period})
    return {"asset_id": asset_id, "period": period, **chart(data, samples)}


@tool("Total cryptocurrency market capitalization")
async def azd_market_cap(samples: Samples = 12):
    """Read the reported total market cap in USD and a sampled one-month chart."""
    data = await fetch(COINS + "/chart/total-marketcap", {"range": "1m"})
    history = chart(data, samples)
    meta = data.get("meta")
    total = meta.get("total_market_cap") if isinstance(meta, dict) else None
    if total is None or type(total) not in (int, float) or not math.isfinite(total) or total < 0:
        raise ApiError("ArzDigital returned an invalid market cap.")
    return {"current_usd": total, "period": "1m", **history}
